# 本地运行手册

## 前置条件

- Docker Desktop，支持 Docker Compose v2。
- Python 3.11–3.12，仅用于运行冒烟脚本和 Worker 开发测试。
- 首次构建需要网络下载 Maven/Python 依赖和所需基础镜像；后续 Maven 与 Python 依赖均有缓存。

## 启动

```powershell
cd C:\path\to\multitenant-llm-platform
Copy-Item .env.example .env
notepad .env
docker compose config
docker compose up -d --build
docker compose ps
python scripts/smoke.py --timeout 120
python scripts/fault_injection.py --timeout 120
python scripts/reconciliation_check.py --timeout 90
python scripts/load_test.py --requests 50 --concurrency 2 --output reports/local-mock-load.json
python scripts/soak_test.py --duration 1800 --output reports/local-mock-soak.json
```

默认 `mock` 配置下，冒烟脚本除成功链路外还会制造两次永久失败，确认任务自动进入 `FAILED` 且后续恢复任务仍能提交。故障注入脚本会短暂停止 Worker 和控制面，验证 RabbitMQ 重试恢复，并在任何结果下尽力恢复服务。连接真实 OpenAI-compatible 服务时可对冒烟脚本使用 `--skip-failure-path`，且不要运行这项本地停机实验。

负载脚本默认并发为 2，与开发租户的并发任务额度一致。它会自动预热并核验每项任务的固定指标；报告只适用于本机确定性 `mock` 平台链路。若修改租户额度，可相应调整 `--concurrency`，但不要把结果表述为真实模型性能。

`reconciliation_check.py` 会故意制造 Redis 配额缺失和终态残留，验证 MySQL/Redis 周期对账。`soak_test.py` 默认以较低速率运行 30 分钟，每 15 秒检查控制面和 Worker 健康，并把所有真实错误和延迟统计写入 JSON。它衡量稳定性，不是峰值吞吐基准。

请至少替换 `.env` 中所有 `change-*` 值和两个 token。如果 RabbitMQ 密码包含 `@`、`:`、`/`、`?` 或 `#`，可以额外设置经过百分号编码的完整 `RABBITMQ_URL`；否则 Worker 会使用分开的 host/user/password/vhost 参数，不需要拼 URL。

冒烟测试会实际穿过 MySQL、Redis、RabbitMQ、Spring Boot 和 FastAPI，并验证任务完成、幂等冲突、分页列表和两个开发租户之间的查询隔离。默认控制面宿主机端口是 `18080`；如在 `.env` 修改 `CONTROL_PLANE_PORT`，运行脚本时也要传入对应的 `--base-url`。

本地入口：

| 服务 | 地址 |
|---|---|
| 控制面 | `http://127.0.0.1:18080` |
| 本地管理页 | `http://127.0.0.1:18080/` |
| 控制面就绪 | `http://127.0.0.1:18080/actuator/health/readiness` |
| Worker 就绪 | `http://127.0.0.1:8000/health/ready` |
| RabbitMQ 管理页 | `http://127.0.0.1:15672` |
| Prometheus | `http://127.0.0.1:9090` |
| Grafana 仪表盘 | `http://127.0.0.1:3000/d/llm-platform/multi-tenant-llm-platform` |
| 控制面原始指标 | `http://127.0.0.1:18080/actuator/prometheus` |
| Worker 原始指标 | `http://127.0.0.1:8000/metrics` |

## 日志与排查

```powershell
docker compose logs --tail 200 control-plane
docker compose logs --tail 200 worker
docker compose logs --tail 200 rabbitmq
docker compose logs --tail 200 prometheus
docker compose logs --tail 200 grafana
```

常见现象：

- 控制面启动失败：先看 MySQL/Flyway 日志，确认 `.env` 中数据库密码一致。
- 宿主机端口冲突：修改 `.env` 中的 `CONTROL_PLANE_PORT`，再重建控制端并向冒烟脚本传入新的地址。
- Worker 一直不就绪：检查 RabbitMQ 凭证、vhost 和 `llm.tasks.v1` 队列。
- 提交返回 `429`：开发租户默认最多两个未完成任务；等待完成或检查 Redis 中的配额键。
- 相同幂等键返回 `409`：该键已经绑定另一份请求，换一个业务键。
- 任务停在 `DISPATCHED`：查看 Worker、控制面日志和 `llm.tasks.dlq.v1`；正常 DLQ 会由控制面自动写回 `FAILED`，持续停留通常表示控制面消费者或 RabbitMQ 不可用。
- Grafana 没有数据：先打开 Prometheus 的 Targets 页面，确认 `control-plane` 和 `worker` 都是 `UP`；新启动时等待一个抓取周期。
- 活动任务和 Redis 预留不一致：等待默认 10 秒对账周期，或运行 `python scripts/reconciliation_check.py` 做可重复的漂移实验。

## 停止与清理

保留 MySQL、Redis、RabbitMQ 数据：

```powershell
docker compose down
```

下面命令会永久删除本项目的本地容器卷，只在确认不需要数据时使用：

```powershell
docker compose down -v
```

## 切换真实兼容接口

在 `.env` 中设置：

```dotenv
MODEL_BACKEND=openai_compatible
OPENAI_BASE_URL=https://your-provider.example/v1
OPENAI_API_KEY=replace-me
```

然后重建 Worker：

```powershell
docker compose up -d --build worker
```

这条路径只实现了 OpenAI-compatible `POST /chat/completions` 适配器；当前尚未进行付费服务商实测。正式使用前应先用少量数据确认模型名、超时、限流、数据合规和账单上限。

## 连接项目一的 Nano-vLLM 服务

先在 Linux GPU 主机按项目一 README 启动端口 `8001` 的服务。若通过 SSH 把该端口转发到 Windows 本机，可使用：

```powershell
ssh -N -L 18001:127.0.0.1:8001 -p <SSH端口> root@<GPU主机>
```

Docker Desktop 中的 Worker 应使用宿主机转发端口：

```dotenv
MODEL_BACKEND=nano_vllm
NANOVLLM_BASE_URL=http://host.docker.internal:18001
NANOVLLM_API_KEY=与GPU服务的NANOVLLM_SERVICE_API_KEY一致
```

然后只重建 Worker：

```powershell
docker compose up -d --build worker
```

在管理页选择 `Nano-vLLM · GPU`，模型路径必须与 GPU 服务启动时的 `--model` 完全一致，温度必须大于 0。先用一条短请求验证，再运行混合负载；不要在服务尚未启动时切换 Worker，否则任务会按重试策略进入重试队列并最终失败。默认 Compose 不启动 GPU 服务，因此本地 CPU 环境仍可零成本使用 `mock`。

完整链路验证使用：

```powershell
python scripts/gpu_e2e.py `
  --model /workspace/models/Qwen3-0.6B `
  --scheduler-policy latency `
  --output reports/gpu-e2e.json
```

脚本会确认控制面和 Worker 就绪、Worker 后端确为 `nano_vllm`，提交真实任务并等待 `COMPLETED`，随后检查结果条目顺序、GPU 运行指标、实际调度策略和结果摘要。它是功能验收，不是压力或性能测试。
