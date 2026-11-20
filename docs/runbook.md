# 本地运行手册

## 前置条件

- Docker Desktop，支持 Docker Compose v2。
- Python 3.11–3.12，仅用于运行冒烟脚本和 Worker 开发测试。
- 首次构建需要网络下载 Maven/Python 依赖和五个基础镜像。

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
python scripts/load_test.py --requests 50 --concurrency 2 --output reports/local-mock-load.json
```

默认 `mock` 配置下，冒烟脚本除成功链路外还会制造两次永久失败，确认任务自动进入 `FAILED` 且后续恢复任务仍能提交。故障注入脚本会短暂停止 Worker 和控制面，验证 RabbitMQ 重试恢复，并在任何结果下尽力恢复服务。连接真实 OpenAI-compatible 服务时可对冒烟脚本使用 `--skip-failure-path`，且不要运行这项本地停机实验。

负载脚本默认并发为 2，与开发租户的并发任务额度一致。它会自动预热并核验每项任务的固定指标；报告只适用于本机确定性 `mock` 平台链路。若修改租户额度，可相应调整 `--concurrency`，但不要把结果表述为真实模型性能。

请至少替换 `.env` 中所有 `change-*` 值和两个 token。如果 RabbitMQ 密码包含 `@`、`:`、`/`、`?` 或 `#`，可以额外设置经过百分号编码的完整 `RABBITMQ_URL`；否则 Worker 会使用分开的 host/user/password/vhost 参数，不需要拼 URL。

冒烟测试会实际穿过 MySQL、Redis、RabbitMQ、Spring Boot 和 FastAPI，并验证任务完成、幂等冲突、分页列表和两个开发租户之间的查询隔离。默认控制面宿主机端口是 `18080`；如在 `.env` 修改 `CONTROL_PLANE_PORT`，运行脚本时也要传入对应的 `--base-url`。

本地入口：

| 服务 | 地址 |
|---|---|
| 控制面 | `http://127.0.0.1:18080` |
| 控制面就绪 | `http://127.0.0.1:18080/actuator/health/readiness` |
| Worker 就绪 | `http://127.0.0.1:8000/health/ready` |
| RabbitMQ 管理页 | `http://127.0.0.1:15672` |

## 日志与排查

```powershell
docker compose logs --tail 200 control-plane
docker compose logs --tail 200 worker
docker compose logs --tail 200 rabbitmq
```

常见现象：

- 控制面启动失败：先看 MySQL/Flyway 日志，确认 `.env` 中数据库密码一致。
- 宿主机端口冲突：修改 `.env` 中的 `CONTROL_PLANE_PORT`，再重建控制端并向冒烟脚本传入新的地址。
- Worker 一直不就绪：检查 RabbitMQ 凭证、vhost 和 `llm.tasks.v1` 队列。
- 提交返回 `429`：开发租户默认最多两个未完成任务；等待完成或检查 Redis 中的配额键。
- 相同幂等键返回 `409`：该键已经绑定另一份请求，换一个业务键。
- 任务停在 `DISPATCHED`：查看 Worker、控制面日志和 `llm.tasks.dlq.v1`；正常 DLQ 会由控制面自动写回 `FAILED`，持续停留通常表示控制面消费者或 RabbitMQ 不可用。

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
