# 多租户大模型批量推理与评测任务平台

Spring Boot 控制面 + FastAPI Worker + MySQL + Redis + RabbitMQ 的可运行工程骨架，面向多租户批量推理、离线评测、配额控制和可靠异步投递。

> 2026-11-20 状态：核心代码、共享契约、容器编排和联调脚本已经实现；FastAPI Worker **16/16 测试通过**，Spring Boot 控制面 **9/9 Java 测试通过**。五容器真实联调、八项主链路检查和三项控制面停机恢复检查全部通过。

## 已实现范围

- `X-Api-Key` 解析租户，所有任务查询都带 `tenant_id` 条件。
- 支持按状态筛选的租户任务分页列表，响应不携带大段请求与结果正文。
- `Idempotency-Key` 绑定请求摘要：同键同请求返回原任务，同键不同请求返回冲突。
- Redis Lua 以任务 ID 集合原子预占/释放租户并发额度；重复释放不会误减其他任务，Redis 不可用时提交失败关闭。
- MySQL 事务同时写任务、尝试记录和 outbox，避免“数据库成功但消息丢失”。
- RabbitMQ publisher confirm、持久化消息、手动 ack、延迟重试队列和死信队列。
- 控制面消费死信队列，幂等地把当前尝试标记为 `FAILED`、保存原因并释放租户配额。
- FastAPI Worker 严格校验消息契约，以可配置并发上限执行批内推理并保持结果顺序，计算 `exact_match` 与 `token_f1`。
- Worker 先提交幂等结果回调，再确认 RabbitMQ 消息；重复投递不会重复完成任务。
- 确定性 `mock` 适配器用于免费联调；OpenAI-compatible HTTP 适配器的请求、鉴权和响应契约已有隔离测试，但尚未连接真实服务商。
- Docker Compose 编排控制面、Worker、MySQL 8.4、Redis 7.4 和 RabbitMQ 4.1。

`mock` 只会回显输入，**不是大模型**，也不能作为模型效果数据。

## 目录

```text
multitenant-llm-platform/
├─ control-plane/       Spring Boot API、租户、配额、任务、outbox
├─ worker/              FastAPI Worker、推理适配器、指标与队列消费者
├─ contracts/           两个服务共享的 JSON Schema
├─ scripts/             主链路冒烟与瞬时故障注入
├─ reports/             实际运行生成的原始报告与口径说明
├─ docs/                架构、运行手册、API 与验证状态
└─ compose.yml          本地五容器编排
```

## 一键运行（需要 Docker Desktop）

在本目录执行：

```powershell
Copy-Item .env.example .env
# 先编辑 .env，把 change-* 密码和两个 token 换掉
docker compose up -d --build
python scripts/smoke.py
python scripts/fault_injection.py
python scripts/load_test.py --requests 50 --concurrency 2
```

冒烟脚本会等待控制面就绪，并核验幂等重放、幂等冲突、单任务隔离、固定指标、任务列表隔离、DLQ 失败、迟到回调保护和失败后配额释放，共八项检查。故障注入脚本还会真实停止控制面，确认消息进入重试队列、服务恢复后任务完成且队列排空。这些数值只是评测链路的功能断言，不是性能或模型质量结论。

负载脚本以租户默认并发额度 2 持续提交确定性 `mock` 任务，并报告真实平台任务吞吐、提交等待和端到端延迟。它只衡量本机 Docker Compose 下的控制面、队列与 Worker 编排开销，不能当作大模型推理吞吐或时延。

2026-11-20 的 50 任务实测为 50/50 完成、总耗时 13.917 秒、3.593 任务/秒，端到端延迟 p50/p95 为 552.5/589.9 ms；原始报告见 [`reports/local-mock-load-2026-11-20.json`](reports/local-mock-load-2026-11-20.json)。这些数据不外推到其他机器或真实模型。

停止服务但保留数据：

```powershell
docker compose down
```

详细步骤和故障排查见 [运行手册](docs/runbook.md)。

## 单独验证 Worker

```powershell
cd worker
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
python scripts/export_contracts.py
```

## 核心接口

- `POST /api/v1/tasks`：提交批量任务，需要 `X-Api-Key` 和 `Idempotency-Key`。
- `GET /api/v1/tasks/{task_id}`：查询本租户任务。
- `GET /api/v1/tasks?status=&page=&size=`：分页查询本租户任务摘要。
- `POST /internal/v1/attempts/results`：Worker 内部幂等回调，不对租户开放。
- `GET /actuator/health/readiness`：控制面就绪检查。
- `GET /health/ready`：Worker 就绪检查。

两个开发租户 API Key 是 `dev-tenant-key` 和 `dev-tenant-b-key`，只用于本地隔离演示。请求样例见 [API 与消息契约](docs/api.md)。

## 设计与证据

- [架构与可靠性边界](docs/architecture.md)
- [本地运行手册](docs/runbook.md)
- [API 与消息契约](docs/api.md)
- [实现进度与验证记录](docs/progress.md)

## 目前不能声称的内容

- 当前通过的是确定性 `mock` 链路，尚未接入真实模型，不能声称模型准确率、吞吐、时延或费用。
- 已完成永久失败 DLQ、控制面瞬时停机和有限并发 `mock` 负载实测；尚未完成长时间稳定性测试或真实模型压力测试。
- 当前是单地域开发版，不含 Kubernetes、多机高可用、对象存储数据集、用户管理后台或生产密钥系统。
- 正常完成和可识别的 DLQ 失败都会按任务 ID 释放 Redis 配额；Redis/回调双重故障仍依靠 TTL，生产版还应增加周期性 MySQL 对账修复任务。

GitHub Actions 已配置 Worker 测试、Java 编译和 Compose 冒烟测试；推送到 GitHub 后仍应以实际 CI 结果为准。
