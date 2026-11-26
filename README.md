# 多租户大模型批量推理与评测任务平台

> A production-minded LLM batch inference platform built with Spring Boot, FastAPI, RabbitMQ, Redis, MySQL, Prometheus and Grafana.

![Java](https://img.shields.io/badge/Java-21-ED8B00?logo=openjdk&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green.svg)
[![CI](https://github.com/Daxiong0703/multitenant-llm-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/Daxiong0703/multitenant-llm-platform/actions/workflows/ci.yml)

配套推理调度仓库：[`nanovllm-mixed-scheduler`](https://github.com/Daxiong0703/nanovllm-mixed-scheduler)

Spring Boot 控制面 + FastAPI Worker + MySQL + Redis + RabbitMQ 的可运行工程骨架，面向多租户批量推理、离线评测、配额控制和可靠异步投递。

> 2026-11-25 状态：核心代码、共享契约、七服务容器编排、Nano-vLLM 调度服务适配和本地管理页已经实现；FastAPI Worker **20/20 测试通过**，Spring Boot 控制面 **13/13 Java 测试通过**。八项主链路、三项控制面停机恢复和两项配额漂移修复检查全部通过；30 分钟稳定性实测完成 720/720 个任务，0 失败；真实 RTX 4090 全链路任务也已从控制面经 RabbitMQ、Worker 和 Nano-vLLM 成功回调。

<p align="center">
  <img src="reports/admin-ui-task-detail-2026-11-22.png" alt="多租户大模型任务管理页" width="900">
</p>

## 架构一览

```mermaid
flowchart LR
    C[租户客户端] --> S[Spring Boot 控制面]
    S --> R[(Redis 配额)]
    S --> M[(MySQL + Outbox)]
    M --> Q[(RabbitMQ)]
    Q --> W[FastAPI Worker]
    W --> L[Mock / OpenAI-compatible / Nano-vLLM]
    W --> S
    S --> P[Prometheus]
    W --> P
    P --> G[Grafana]
```

## 已实现范围

- `X-Api-Key` 解析租户，所有任务查询都带 `tenant_id` 条件。
- 支持按状态筛选的租户任务分页列表，响应不携带大段请求与结果正文。
- `Idempotency-Key` 绑定请求摘要：同键同请求返回原任务，同键不同请求返回冲突。
- Redis Lua 以任务 ID 集合原子预占/释放租户并发额度；重复释放不会误减其他任务，Redis 不可用时提交失败关闭。
- 控制面周期性以 MySQL 权威状态对账 Redis：补回缺失的活动任务预留，清理明确终态的残留预留。
- MySQL 事务同时写任务、尝试记录和 outbox，避免“数据库成功但消息丢失”。
- RabbitMQ publisher confirm、持久化消息、手动 ack、延迟重试队列和死信队列。
- 控制面消费死信队列，幂等地把当前尝试标记为 `FAILED`、保存原因并释放租户配额。
- FastAPI Worker 严格校验消息契约，以可配置并发上限执行批内推理并保持结果顺序，计算 `exact_match` 与 `token_f1`。
- 支持 `nano_vllm` 批量后端；任务可选择 `upstream`、`latency` 或 `balanced`，结果保存逐条 TTFT、平均 ITL、总耗时、token 数和 KV block 峰值。
- Worker 先提交幂等结果回调，再确认 RabbitMQ 消息；重复投递不会重复完成任务。
- 确定性 `mock` 适配器用于免费联调；OpenAI-compatible HTTP 适配器的请求、鉴权和响应契约已有隔离测试，但尚未连接真实服务商。
- Spring Boot 同源提供无需构建工具的本地管理页，可提交批量任务、筛选状态并查看质量指标与 Nano-vLLM 运行指标。
- 控制面和 Worker 均暴露 Prometheus 指标；Grafana 自动加载平台仪表盘。
- Docker Compose 编排控制面、Worker、MySQL 8.4、Redis 7.4、RabbitMQ 4.1、Prometheus 3.5 和 Grafana 12.1。

`mock` 只会回显输入，**不是大模型**，也不能作为模型效果数据。

启动后打开 `http://127.0.0.1:18080/` 即可使用管理页；本地开发租户默认密钥为 `dev-tenant-key`。

## 目录

```text
multitenant-llm-platform/
├─ control-plane/       Spring Boot API、租户、配额、任务、outbox
├─ worker/              FastAPI Worker、推理适配器、指标与队列消费者
├─ contracts/           两个服务共享的 JSON Schema
├─ observability/       Prometheus 抓取配置与 Grafana 预置仪表盘
├─ scripts/             一键演示、冒烟、故障、对账、负载与长稳脚本
├─ reports/             实际运行生成的原始报告与口径说明
├─ docs/                架构、运行手册、API 与验证状态
└─ compose.yml          本地七服务编排
```

## 一键运行（需要 Docker Desktop）

最简单的入口会启动、等待就绪并完成八项端到端检查：

```powershell
python scripts/demo.py
```

已构建过时可使用 `python scripts/demo.py --skip-build`。需要一次执行故障恢复、配额对账和有界负载检查时使用 `python scripts/demo.py --full --skip-build`。

也可以逐项执行：

```powershell
Copy-Item .env.example .env
# 先编辑 .env，把 change-* 密码和两个 token 换掉
docker compose up -d --build
python scripts/smoke.py
python scripts/fault_injection.py
python scripts/reconciliation_check.py
python scripts/load_test.py --requests 50 --concurrency 2
python scripts/soak_test.py --duration 1800 --output reports/local-mock-soak.json
```

冒烟脚本会等待控制面就绪，并核验幂等重放、幂等冲突、单任务隔离、固定指标、任务列表隔离、DLQ 失败、迟到回调保护和失败后配额释放，共八项检查。故障注入脚本还会真实停止控制面，确认消息进入重试队列、服务恢复后任务完成且队列排空。这些数值只是评测链路的功能断言，不是性能或模型质量结论。

负载脚本以租户默认并发额度 2 持续提交确定性 `mock` 任务，并报告真实平台任务吞吐、提交等待和端到端延迟。它只衡量本机 Docker Compose 下的控制面、队列与 Worker 编排开销，不能当作大模型推理吞吐或时延。

2026-11-20 的 50 任务实测为 50/50 完成、总耗时 13.917 秒、3.593 任务/秒，端到端延迟 p50/p95 为 552.5/589.9 ms；原始报告见 [`reports/local-mock-load-2026-11-20.json`](reports/local-mock-load-2026-11-20.json)。这些数据不外推到其他机器或真实模型。

2026-11-22 的限速稳定性实测持续 1,800 秒、并发 2、每 5 秒提交一轮：720/720 个任务完成，0 失败，120 次健康检查通过，配额 429 重试为 0；端到端延迟 p50/p95/p99 为 343.7/581.5/614.7 ms，最大 670.2 ms。原始报告见 [`reports/local-mock-soak-2026-11-22.json`](reports/local-mock-soak-2026-11-22.json)。这是低速稳定性证据，不是峰值吞吐测试。

项目一 GPU 服务和 SSH 端口转发就绪、Worker 以 `nano_vllm` 后端启动后，可复现真实 GPU 全链路检查：

```powershell
python scripts/gpu_e2e.py --scheduler-policy latency --output reports/gpu-e2e.json
```

2026-11-25 的真实任务 `a907b78e-ccdb-4857-8090-44c93a393da1` 依次到达 `QUEUED`、`DISPATCHED`、`COMPLETED`，两条预测都保存了实际 `latency` 策略、TTFT、ITL、token 数和 KV block 峰值。原始报告见 [`reports/gpu-e2e-2026-11-25.json`](reports/gpu-e2e-2026-11-25.json)。该单任务只证明完整功能链路，不是吞吐、容量、模型准确率或策略优劣结论。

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

没有本机 Maven 时，也可以通过 Docker 运行控制面完整测试：

```bash
docker build --target test -f control-plane/Dockerfile control-plane
```

## 核心接口

- `POST /api/v1/tasks`：提交批量任务，需要 `X-Api-Key` 和 `Idempotency-Key`。
- `GET /api/v1/tasks/{task_id}`：查询本租户任务。
- `GET /api/v1/tasks?status=&page=&size=`：分页查询本租户任务摘要。
- `POST /internal/v1/attempts/results`：Worker 内部幂等回调，不对租户开放。
- `GET /actuator/health/readiness`：控制面就绪检查。
- `GET /health/ready`：Worker 就绪检查。
- `GET /actuator/prometheus`：控制面 Prometheus 指标。
- `GET /metrics`：Worker Prometheus 指标。

两个开发租户 API Key 是 `dev-tenant-key` 和 `dev-tenant-b-key`，只用于本地隔离演示。请求样例见 [API 与消息契约](docs/api.md)。

## 设计与证据

- [架构与可靠性边界](docs/architecture.md)
- [本地运行手册](docs/runbook.md)
- [API 与消息契约](docs/api.md)
- [实现进度与验证记录](docs/progress.md)
- [可观测性与配额对账](docs/observability.md)
- [五分钟演示与答辩流程](docs/demo-guide.md)

## 目前不能声称的内容

- 完整平台既通过确定性 `mock` 冒烟，也完成一次真实 RTX 4090 功能任务；单次两条请求不能据此声称模型准确率、平台容量或调度策略性能提升。
- 已完成永久失败 DLQ、控制面瞬时停机、配额漂移修复和有限并发 `mock` 负载实测；这仍不等同于真实模型压力测试。
- 当前是单地域开发版，包含本地任务管理页，但不含 Kubernetes、多机高可用、对象存储数据集、用户账户管理或生产密钥系统。
- 正常完成和可识别的 DLQ 失败都会按任务 ID 释放 Redis 配额；周期对账处理可识别的 MySQL/Redis 漂移，未知孤儿记录仍保守依靠 TTL。生产版还应增加告警、分布式互斥和专项故障演练。

GitHub Actions 已配置 Worker 测试、Java 编译和 Compose 冒烟测试；推送到 GitHub 后仍应以实际 CI 结果为准。
