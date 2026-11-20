# 实现进度与验证记录

记录日期：2026-11-20（Asia/Shanghai）。

| 部分 | 实现状态 | 本轮验证 | 结论 |
|---|---|---|---|
| FastAPI 契约、指标、处理器、内部 API | 已实现 | Python 3.11 容器运行完整测试 | 16/16 通过，0.166 秒 |
| `mock` 推理适配器 | 已实现 | 固定样例 | 仅验证链路，不是 LLM |
| OpenAI-compatible 适配器 | 已实现 | `MockTransport` 校验路径、鉴权、请求和异常响应 | 协议契约通过；外部真实服务仍待验证 |
| RabbitMQ 消费、重试、DLQ、手动 ack | 已实现 | 永久失败与控制面停机均真实注入 | DLQ 失败闭环和瞬时重试恢复均通过 |
| JSON Schema | 已生成 | Worker 测试、消息消费和结果回调实际使用 | 当前契约可用；CI 仍负责检查生成漂移 |
| Spring Boot 控制面 | 已实现 | JDK 21.0.9 + Maven 3.10.1，9 个 JUnit 测试 | 9/9 通过，`BUILD SUCCESS` |
| MySQL Flyway 迁移 | 已实现 | MySQL 8.4 实跑 V1、V2 | 两次迁移均成功，历史表记录 `success=1` |
| Redis Lua 配额 | 已实现 | Redis Set 按任务 ID 预占，失败后恢复与并发 2 负载实跑 | 重复释放天然幂等，不会误减其他任务 |
| Docker Compose 五服务 | 已实现 | Docker 29.9.3 / Compose 5.7.0 / WSL2 实跑 | 五服务启动，基础设施与 Worker 健康 |
| `scripts/smoke.py` | 已实现 | 正常、冲突、单任务隔离、指标、分页列表、DLQ、迟到回调、失败后恢复 | 八项端到端断言全部通过 |
| `scripts/fault_injection.py` | 已实现 | 确定性停止控制面并单独启动 Worker | 进入重试队列、恢复完成、队列排空三项全部通过 |
| `scripts/load_test.py` | 已实现 | 50 个计时任务、并发 2、预热 2、确定性 `mock` | 50/50 完成；原始 JSON 已保存 |

## 已运行命令

```powershell
cd worker
python -m unittest discover -s tests -v
```

最终代码在已构建的 Python 3.11 Worker 容器内实际输出 `Ran 16 tests in 0.166s`、`OK`。除消息重试与死信外，新增测试验证批内并发不超过配置上限、结果顺序稳定、单条失败会取消未完成同伴调用，以及 OpenAI-compatible 请求与异常响应契约。早期隔离环境的 `pip check` 报告 `No broken requirements found`。根据 Starlette 当前测试客户端要求，开发依赖锁定 `httpx2 2.16.2`；生产 Worker 调外部兼容接口仍使用 `httpx 0.28.1`。

```powershell
cd control-plane
mvn --batch-mode --no-transfer-progress test
```

最终离线复跑输出：`Tests run: 9, Failures: 0, Errors: 0, Skipped: 0`，`BUILD SUCCESS`，总耗时 37.855 秒。3 个死信测试覆盖正常路由、损坏消息安全丢弃和错误原因长度上限。`mvn package` 也在 Docker 构建中成功生成 Spring Boot 可执行 jar。本机复用了 Android Studio 自带的 JDK 21.0.9，并使用校验 SHA-512 后的 Apache Maven 3.10.1 便携包。

```powershell
docker compose up -d --build
python scripts/smoke.py --timeout 180
python scripts/fault_injection.py --timeout 120
python scripts/load_test.py --requests 50 --concurrency 2 --warmup-requests 2 --output reports/local-mock-load-2026-11-20.json
```

完善版冒烟结果：正常任务 `40c61b22-0a98-4127-af5f-bfb3901cb23f` 到达 `COMPLETED`；分页列表能按状态找到它，另一个租户列表不可见。故意提交的任务 `92910162-6191-47ca-b130-0ce798434987` 与 `e4b7b6b5-9c3c-44c2-849d-dc093e5e6a2f` 都经 DLQ 转为 `FAILED`；迟到成功回调被拒绝；恢复任务 `ef5d0f0e-b098-41c9-ae2b-cd38ce26c61a` 随后完成。八项检查全部为 `true`。

确定性停机实验先停止 Worker，待任务投递后停止控制面，再绕过 Compose 依赖单独启动 Worker。任务 `f6695dfc-3275-4402-a865-3513d6c743eb` 在回调不可达时进入重试队列，控制面恢复后到达 `COMPLETED`，重试队列最终为 0；三项检查全部通过，本轮恢复实验耗时 30.828 秒。以上均为功能与可靠性断言，不是性能基准。

有限并发负载实测使用同一五容器环境、确定性 `mock`、50 个计时任务、并发 2 和 2 个预热任务：50/50 完成，墙钟 13.9165 秒，3.5929 任务/秒；提交耗时 p50/p95 为 28.1/48.2 ms，端到端耗时 p50/p95 为 552.5/589.9 ms，配额 429 重试为 0。原始数据位于 `reports/local-mock-load-2026-11-20.json`。该结果只描述本机平台编排开销，不是 LLM 推理性能，也不代表生产容量。

## 环境限制

本轮环境为 Windows 10.0.26200、WSL 3.0.5.0、Linux 内核 6.18.58.1、Docker Engine 29.9.3、Docker Compose 5.7.0。联调中实际发现并修复了两项问题：

1. Spring Boot 4 的 Flyway 自动配置需要 `spring-boot-starter-flyway`；仅添加 `flyway-core` 时不会执行迁移。
2. 本机 `8080` 已被其他程序占用，因此控制面的默认宿主机端口改为 `18080`；容器内部仍为 `8080`。

首次下载基础镜像和 Maven 依赖受网络波动影响，曾出现一次 Maven Central 响应不完整，利用缓存重试后构建成功；一次冷缓存 Worker 依赖安装曾耗时 2,077.8 秒。Worker Dockerfile 已拆分依赖层，实际再次构建时依赖层命中缓存，总墙钟降至 19.649 秒；这只是构建工程性记录，不是平台性能。当前没有接入付费模型，也没有执行真实模型负载或长时间稳定性测试；这些数据必须在对应实验真实运行后再记录。
