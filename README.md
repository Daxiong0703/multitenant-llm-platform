# 多租户大模型批量推理与评测任务平台

Spring Boot 控制面 + FastAPI Worker + MySQL + Redis + RabbitMQ 的可运行工程骨架，面向多租户批量推理、离线评测、配额控制和可靠异步投递。

> 2026-11-20 状态：核心代码、共享契约、容器编排和联调脚本已经实现；FastAPI Worker **12/12 测试通过**，Spring Boot 控制面 **9/9 Java 测试通过**。MySQL、Redis、RabbitMQ、控制面和 Worker 已在本机 Docker Desktop/WSL2 中完成真实联调，七项增强冒烟检查全部通过。

## 已实现范围

- `X-Api-Key` 解析租户，所有任务查询都带 `tenant_id` 条件。
- `Idempotency-Key` 绑定请求摘要：同键同请求返回原任务，同键不同请求返回冲突。
- Redis Lua 脚本原子预占/释放租户并发额度；Redis 不可用时提交失败关闭。
- MySQL 事务同时写任务、尝试记录和 outbox，避免“数据库成功但消息丢失”。
- RabbitMQ publisher confirm、持久化消息、手动 ack、延迟重试队列和死信队列。
- 控制面消费死信队列，幂等地把当前尝试标记为 `FAILED`、保存原因并释放租户配额。
- FastAPI Worker 严格校验消息契约，执行批量推理，计算 `exact_match` 与 `token_f1`。
- Worker 先提交幂等结果回调，再确认 RabbitMQ 消息；重复投递不会重复完成任务。
- 确定性 `mock` 适配器用于免费联调；另有 OpenAI-compatible HTTP 适配器，但尚未连接真实服务商。
- Docker Compose 编排控制面、Worker、MySQL 8.4、Redis 7.4 和 RabbitMQ 4.1。

`mock` 只会回显输入，**不是大模型**，也不能作为模型效果数据。

## 目录

```text
multitenant-llm-platform/
├─ control-plane/       Spring Boot API、租户、配额、任务、outbox
├─ worker/              FastAPI Worker、推理适配器、指标与队列消费者
├─ contracts/           两个服务共享的 JSON Schema
├─ scripts/smoke.py     端到端冒烟测试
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
```

冒烟脚本会等待控制面就绪，提交两条 `mock` 数据并轮询到 `COMPLETED`。它还会核验同键同请求复用原任务、同键不同请求返回 `409`、另一个有效租户查询得到 `404`，以及固定样例的 `exact_match=0.5`、`token_f1=0.75`。默认 `mock` 部署还会制造两次不兼容后端任务，验证 DLQ 自动转为 `FAILED`、迟到成功回调不能覆盖失败终态，再提交恢复任务证明失败配额已释放。这些数值只是评测链路的功能断言，不是性能或模型质量结论。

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
- 已完成可识别永久失败的 DLQ 故障路径实测；尚未完成瞬时网络故障的端到端重试注入、压力测试或长时间稳定性测试。
- 当前是单地域开发版，不含 Kubernetes、多机高可用、对象存储数据集、用户管理后台或生产密钥系统。
- 正常完成和可识别的 DLQ 失败都会主动释放 Redis 配额；Redis/回调双重故障仍依靠 TTL，生产版还应增加周期性 MySQL 对账修复任务。

GitHub Actions 已配置 Worker 测试、Java 编译和 Compose 冒烟测试；推送到 GitHub 后仍应以实际 CI 结果为准。
