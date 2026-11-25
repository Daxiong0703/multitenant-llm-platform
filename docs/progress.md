# 实现进度与验证记录

记录日期：2026-11-25（Asia/Shanghai）。

| 部分 | 实现状态 | 本轮验证 | 结论 |
|---|---|---|---|
| FastAPI 契约、指标、处理器、内部 API | 已实现 | Python 3.11 当前 Worker 镜像运行完整测试 | 20/20 通过，0.181 秒 |
| `mock` 推理适配器 | 已实现 | 固定样例 | 仅验证链路，不是 LLM |
| OpenAI-compatible 适配器 | 已实现 | `MockTransport` 校验路径、鉴权、请求和异常响应 | 协议契约通过；外部真实服务仍待验证 |
| Nano-vLLM 批量适配器 | 已实现 | `MockTransport` 契约测试；真实 RTX 4090 服务 ready；Worker 以 `nano_vllm` 启动；最终队列任务完成 | 控制面、RabbitMQ、Worker、GPU 推理和结果回调全链路实测通过 |
| RabbitMQ 消费、重试、DLQ、手动 ack | 已实现 | 永久失败与控制面停机均真实注入 | DLQ 失败闭环和瞬时重试恢复均通过 |
| JSON Schema | 已生成 | Worker 测试、消息消费和结果回调实际使用 | 当前契约可用；CI 仍负责检查生成漂移 |
| Spring Boot 控制面 | 已实现 | Maven 3.9 / JDK 21 Linux 容器，13 个 JUnit 测试 | 13/13 通过，`BUILD SUCCESS` |
| 本地管理页 | 已实现 | 浏览器桌面 1440×900、手机 390×844、真实提交和结果弹窗 | 页面 200；任务 `28f4734d…` 完成，指标正确显示 |
| MySQL Flyway 迁移 | 已实现 | MySQL 8.4 实跑 V1、V2 | 两次迁移均成功，历史表记录 `success=1` |
| Redis Lua 配额 | 已实现 | Redis Set 按任务 ID 预占，失败后恢复与并发 2 负载实跑 | 重复释放天然幂等，不会误减其他任务 |
| Docker Compose 七服务 | 已实现 | Docker 29.9.3 / Compose 5.7.0 / WSL2 实跑 | 七服务均启动；基础设施、Worker、Prometheus、Grafana 健康 |
| Prometheus + Grafana | 已实现 | 两个抓取目标、预置数据源与固定 UID 仪表盘实测 | `control-plane`、`worker` target 均为 `up`，仪表盘 API 返回 200 |
| MySQL/Redis 配额对账 | 已实现 | 故意删除活动预留、故意插入终态残留 | 缺失自动补回、残留自动移除，两项均通过 |
| `scripts/smoke.py` | 已实现 | 正常、冲突、单任务隔离、指标、分页列表、DLQ、迟到回调、失败后恢复 | 八项端到端断言全部通过 |
| `scripts/fault_injection.py` | 已实现 | 确定性停止控制面并单独启动 Worker | 进入重试队列、恢复完成、队列排空三项全部通过 |
| `scripts/load_test.py` | 已实现 | 50 个计时任务、并发 2、预热 2、确定性 `mock` | 50/50 完成；原始 JSON 已保存 |
| `scripts/soak_test.py` | 已实现 | 1,800 秒、并发 2、每 5 秒一轮、每 15 秒健康检查 | 720/720 完成、0 失败、120 次健康检查通过 |
| `scripts/gpu_e2e.py` | 已实现 | 真实 `nano_vllm` 任务、两条提示、`latency` 策略 | `QUEUED -> DISPATCHED -> COMPLETED`；六项证据断言通过 |

## 已运行命令

```powershell
cd worker
python -m unittest discover -s tests -v
```

2026-11-25 最终代码在已构建的 Python 3.11 Worker 镜像内实际输出 `Ran 20 tests in 0.181s`、`OK`。除消息重试与死信外，测试覆盖批内并发上限、结果顺序、同伴取消、OpenAI-compatible 协议、Nano-vLLM 批量契约、策略一致性、运行指标保存和重试摘要稳定性。根据 Starlette 当前测试客户端要求，开发依赖锁定 `httpx2 2.16.2`；生产 Worker 调模型服务仍使用 `httpx 0.28.1`。

```powershell
cd control-plane
mvn --batch-mode --no-transfer-progress test
```

2026-11-22 最终复跑输出：`Tests run: 13, Failures: 0, Errors: 0, Skipped: 0`，`BUILD SUCCESS`，缓存命中后总耗时 23.772 秒。其中新增契约用例覆盖 Nano-vLLM 后端、命名调度策略和运行指标结构，另两项服务用例覆盖跨字段配置拒绝。首次填充独立 Maven 缓存耗时 3 分 43 秒，主要是依赖下载，不作为代码性能数据。`mvn package` 也在 Docker 构建中成功生成 Spring Boot 可执行 jar。

```powershell
docker compose up -d --build
python scripts/smoke.py --timeout 180
python scripts/reconciliation_check.py --timeout 90
python scripts/fault_injection.py --timeout 120
python scripts/load_test.py --requests 50 --concurrency 2 --warmup-requests 2 --output reports/local-mock-load-2026-11-20.json
python scripts/soak_test.py --duration 1800 --concurrency 2 --round-interval 5 --output reports/local-mock-soak-2026-11-22.json
```

新版契约和管理页部署后的冒烟结果：正常任务 `42c44cc7-e6be-4ce6-93bc-24e06f17535f` 到达 `COMPLETED`；请求 JSON 自动保存 `scheduler_policy=upstream`。故意提交的两个不匹配任务经 DLQ 转为 `FAILED`，迟到回调被拒绝，恢复任务随后完成，八项检查全部为 `true`。随后通过管理页提交任务 `28f4734d-1dc6-47ba-a340-c93c9658e269`，页面先显示排队并自动刷新为完成，结果弹窗显示回显文本与两个 1.000 指标；截图位于 `reports/admin-ui-task-detail-2026-11-22.png`。

确定性停机实验先停止 Worker，待任务投递后停止控制面，再绕过 Compose 依赖单独启动 Worker。任务 `f6695dfc-3275-4402-a865-3513d6c743eb` 在回调不可达时进入重试队列，控制面恢复后到达 `COMPLETED`，重试队列最终为 0；三项检查全部通过，本轮恢复实验耗时 30.828 秒。以上均为功能与可靠性断言，不是性能基准。

配额对账实验先停止 Worker，删除活动任务 `a46cfd9d-8c4e-4ae6-b286-ecda4001322b` 的 Redis 集合成员并确认控制面自动补回；任务完成后再次插入该成员并确认自动移除。两项检查均为 `true`，实测耗时 20.828 秒。

有限并发负载实测使用确定性 `mock`、50 个计时任务、并发 2 和 2 个预热任务：50/50 完成，墙钟 13.9165 秒，3.5929 任务/秒；提交耗时 p50/p95 为 28.1/48.2 ms，端到端耗时 p50/p95 为 552.5/589.9 ms，配额 429 重试为 0。原始数据位于 `reports/local-mock-load-2026-11-20.json`。该结果只描述本机平台编排开销，不是 LLM 推理性能，也不代表生产容量。

30 分钟限速稳定性实测使用七服务环境、确定性 `mock`、并发 2、每 5 秒提交一轮：720/720 个任务完成，0 失败，120 次健康检查通过，配额 429 重试为 0；端到端延迟 p50/p95/p99 为 343.7/581.5/614.7 ms，最大 670.2 ms。原始数据位于 `reports/local-mock-soak-2026-11-22.json`。这是稳定性证据而非峰值负载数据。

## Nano-vLLM GPU 联调状态

2026-11-24 在真实 RTX 4090 上启动项目一的 Nano-vLLM FastAPI 服务，ready 检查成功，两次直接批量推理请求均返回 HTTP 200，并验证空闲期调度策略切换。随后通过本机 SSH 隧道把项目二 Worker 配置为 `MODEL_BACKEND=nano_vllm`，Worker 健康接口返回 `backend=nano_vllm`。这证明模型服务与 Worker 的配置、网络和健康检查可以接通。

2026-11-25 实例重新获得同型号 RTX 4090 后，启动 Qwen3-0.6B 常驻服务，通过本机 `18001 -> GPU 8001` SSH 隧道连接 Docker Worker，并运行 `scripts/gpu_e2e.py`。任务 `a907b78e-ccdb-4857-8090-44c93a393da1` 从 `QUEUED` 进入 `DISPATCHED`，最终到达 `COMPLETED`；Worker 回传两条预测及真实 `latency` 策略运行指标，六项脚本断言全部为 `true`。从提交到脚本观察完成的墙钟时间为 2,734.0 ms；两条模型内部耗时分别为 1,742.075 ms 和 1,741.956 ms，TTFT 分别为 1,239.708 ms 和 1,239.589 ms，KV block 峰值均为 2。原始任务、状态、文本、质量指标与运行指标完整保存在 `reports/gpu-e2e-2026-11-25.json`，SHA-256 为 `DA282DF2A6CF06F0A51268E1EEDDC0D3C369850CE7E0D731D033ECBAAABE780A`。

这是一次功能验收任务，不是性能基准：样本只有两条，模型输出的 `exact_match` 与 `token_f1` 均为 0，既不能据此评价模型总体质量，也不能与既有调度性能实验混用。它证明的是消息投递、真实 GPU 推理、运行指标传递和幂等结果回调已经闭环。

## 环境限制

本轮环境为 Windows 10.0.26200、WSL 3.0.5.0、Linux 内核 6.18.58.1、Docker Engine 29.9.3、Docker Compose 5.7.0。联调中实际发现并修复了两项问题：

1. Spring Boot 4 的 Flyway 自动配置需要 `spring-boot-starter-flyway`；仅添加 `flyway-core` 时不会执行迁移。
2. 本机 `8080` 已被其他程序占用，因此控制面的默认宿主机端口改为 `18080`；容器内部仍为 `8080`。

首次下载基础镜像和 Maven 依赖受网络波动影响，曾出现一次 Maven Central 响应不完整，利用缓存重试后构建成功；一次冷缓存 Worker 依赖安装曾耗时 2,077.8 秒。Worker Dockerfile 已拆分依赖层；控制面 Dockerfile 也改为 BuildKit Maven 缓存并只预解析项目依赖，避免每次源码改动重复下载无关插件。全部缓存命中时，控制面镜像复建实测为 2.711 秒。这只是构建工程性记录，不是平台性能。当前没有接入付费模型；本地 `mock` 链路和真实 Nano-vLLM GPU 全链路均已完成。云平台关机会归还 GPU，后续复测仍可能受库存影响，但不影响已经回收的报告和日志。
