# 架构与可靠性边界

## 请求主链路

```mermaid
flowchart LR
    C[租户客户端] -->|API Key + 幂等键| S[Spring Boot 控制面]
    S -->|按任务 ID 原子预占| R[(Redis 配额集合)]
    S -->|同一事务| M[(MySQL 任务 + Outbox)]
    O[Outbox Relay] -->|Publisher Confirm| Q[(RabbitMQ)]
    M --> O
    Q -->|手动 ACK| W[FastAPI Worker]
    W --> A[Mock 或 OpenAI-compatible 适配器]
    W --> N[Nano-vLLM 批量调度服务]
    W -->|尝试 ID 幂等回调| S
    W -->|永久失败或重试耗尽| D[(RabbitMQ DLQ)]
    D -->|当前尝试失败补偿| S
    S -->|完成后释放| R
    S -.->|周期对账| R
    S -->|Micrometer 指标| P[Prometheus]
    W -->|Worker 指标| P
    P --> G[Grafana 仪表盘]
```

提交接口不直接向 RabbitMQ 发送。它在一个 MySQL 事务中写入 `inference_tasks`、`task_attempts` 和 `outbox_events`。独立 relay 只发布尚未标记完成的 outbox，收到 broker confirm 后再记录 `published_at`。

## 多租户隔离

1. 外部 API 只接受 API Key，不接受客户端自报的 `tenant_id`。
2. 服务端把 API Key 做 SHA-256 后查询活动租户。
3. 任务、尝试、outbox 和指标表都持有 `tenant_id`。
4. 查询和幂等唯一键都以租户为边界。
5. Worker 回调同时校验任务、租户和当前尝试 ID；回调使用单独的内部 token。

这是应用层和数据层联合隔离，不是数据库独立实例隔离。生产环境仍需密钥轮换、TLS、网络策略和审计告警。

## 投递语义

系统提供的是 **at-least-once（至少一次）**，不是端到端 exactly-once：

- relay 在 RabbitMQ 确认后、写回 MySQL 前崩溃，消息可能再次发布。
- Worker 在回调成功后、ack 前崩溃，消息可能再次消费。
- 控制面用 `current_attempt_id + result_sha256` 接受相同结果重放，拒绝同一尝试的不同结果。
- Worker 的结果摘要覆盖预测与聚合指标，但排除每次重跑都会变化的起止时间。

所以正确表达是“至少一次投递 + 幂等落库”，不能把它包装成严格 exactly-once。

## 重试与死信

- 消息格式错误或字段校验失败：直接发布到死信交换机；没有可信任务身份的毒消息由控制面记录日志后确认，避免无限热循环。
- Worker 后端不匹配：发布带失败原因的死信消息；控制面根据任务、租户和当前尝试 ID 幂等标记 `FAILED`。
- 模型、网络或回调异常：发布到带 TTL 的重试队列；到期后由 RabbitMQ 转回主队列。
- `x-retry-count` 达到上限：进入死信队列。
- 只有重试/死信消息成功发布后，Worker 才 ack 原消息；发布失败时保留原消息供 broker 重投。

实际故障注入会先停止 Worker、提交并投递任务，再停止控制面并单独启动 Worker。回调失败后消息进入 TTL 重试队列；控制面恢复后同一任务自动完成，最终重试队列排空。

## 批内执行

单个任务最多包含 100 条数据。普通逐条适配器使用 `WORKER_ITEM_CONCURRENCY` 限制同时进行的模型调用数，默认 4；结果顺序与提交顺序一致，任一调用失败时会取消并等待其余未完成调用结束，再把整项任务交给 RabbitMQ 重试。Nano-vLLM 适配器走一次批量调用，使一批长短 prompts 同时进入项目一的 scheduler；GPU 服务自身用进程内锁串行访问一个引擎。RabbitMQ `WORKER_PREFETCH_COUNT` 控制同时持有的任务消息数，与批内并发和 GPU 批处理是三个不同层级。

Nano-vLLM 返回的运行指标会进入任务 `result_json`，但不会加入稳定结果摘要。原因是相同消息重试时文本与质量指标应保持一致，TTFT/ITL 等运行时数据天然会波动；若把它们纳入摘要，同一尝试的合法重放会被误判为不同结果。

控制面的 DLQ consumer 在同一事务中锁定当前任务，拒绝旧 attempt 覆盖新 attempt，也不会把已完成任务改成失败；事务提交后释放 Redis 配额。重复死信是幂等的。

MySQL 是任务状态的事实来源。周期对账会补回 MySQL 中仍活动、但 Redis 已缺失的任务 ID，也会删除 MySQL 已明确终态的 Redis 残留。对 MySQL 暂时查不到的 Redis 成员采取保守策略，不立即删除，避免与尚未提交的创建事务竞争；这类未知记录仍由 TTL 兜底。

## 数据表

| 表 | 作用 | 关键约束 |
|---|---|---|
| `tenants` | 租户、API Key 摘要、并发额度 | API Key 摘要唯一 |
| `inference_tasks` | 权威任务状态和请求/结果 JSON | `(tenant_id, idempotency_key)` 唯一 |
| `task_attempts` | 每次执行尝试 | `(task_id, attempt_no)` 唯一 |
| `outbox_events` | 待发布事件 | 只发布 `published_at IS NULL` |
| `evaluation_results` | 聚合指标索引 | `(task_id, metric_name)` 唯一 |

## 安全边界

- 队列消息中的回调只能是固定相对路径，回调主机来自 Worker 可信配置，避免消息触发任意 SSRF。
- 租户 API Key 和 Worker token 不写入镜像；`.env.example` 只提供占位符。
- 对外只暴露控制面、Worker 健康/内部演示端口和 RabbitMQ 管理端口；MySQL、Redis、AMQP 不映射到宿主机。
- Actuator 只暴露 `health`、`info` 与 Prometheus 指标；Prometheus、Grafana 和 Worker 指标端口仅适用于本地开发演示，生产部署必须通过网络策略和认证保护。
- 这是开发编排；生产环境仍应禁用 Worker 的 `run-once` 端口、关闭 RabbitMQ 管理公网入口并使用 secret manager。
