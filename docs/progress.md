# 实现进度与验证记录

记录日期：2026-11-20（Asia/Shanghai）。

| 部分 | 实现状态 | 本轮验证 | 结论 |
|---|---|---|---|
| FastAPI 契约、指标、处理器、内部 API | 已实现 | Python 3.11 容器运行完整测试 | 12/12 通过，0.143 秒 |
| `mock` 推理适配器 | 已实现 | 固定样例 | 仅验证链路，不是 LLM |
| OpenAI-compatible 适配器 | 已实现 | 未连接外部服务 | 待真实接口验证 |
| RabbitMQ 消费、重试、DLQ、手动 ack | 已实现 | RabbitMQ 4.1 实跑两条永久失败任务 | 两条任务均经 DLQ 转为 `FAILED`，原因保留；瞬时故障的端到端重试注入待测 |
| JSON Schema | 已生成 | Worker 测试、消息消费和结果回调实际使用 | 当前契约可用；CI 仍负责检查生成漂移 |
| Spring Boot 控制面 | 已实现 | JDK 21.0.9 + Maven 3.10.1，9 个 JUnit 测试 | 9/9 通过，`BUILD SUCCESS` |
| MySQL Flyway 迁移 | 已实现 | MySQL 8.4 实跑 V1、V2 | 两次迁移均成功，历史表记录 `success=1` |
| Redis Lua 配额 | 已实现 | Redis 7.4 参与失败补偿与恢复任务 | 两个失败任务后仍可提交并完成恢复任务，配额释放闭环通过；并发压测待做 |
| Docker Compose 五服务 | 已实现 | Docker 29.9.3 / Compose 5.7.0 / WSL2 实跑 | 五服务启动，基础设施与 Worker 健康 |
| `scripts/smoke.py` | 已实现 | 正常、冲突、隔离、指标、DLQ 失败、迟到回调、失败后恢复 | 七项端到端断言全部通过 |

## 已运行命令

```powershell
cd worker
python -m unittest discover -s tests -v
```

最终代码在已构建的 Python 3.11 Worker 容器内实际输出 `Ran 12 tests in 0.143s`、`OK`。其中新增 3 个消息路由测试，分别覆盖永久错误直接进入 DLQ、瞬时错误进入重试队列，以及超过重试上限或消息损坏时进入 DLQ。早期隔离环境的 `pip check` 报告 `No broken requirements found`。根据 Starlette 当前测试客户端要求，开发依赖锁定 `httpx2 2.16.2`；生产 Worker 调外部兼容接口仍使用 `httpx 0.28.1`。

```powershell
cd control-plane
mvn --batch-mode --no-transfer-progress test
```

最终离线复跑输出：`Tests run: 9, Failures: 0, Errors: 0, Skipped: 0`，`BUILD SUCCESS`，总耗时 25.964 秒。新增的 3 个测试覆盖正常死信路由、损坏消息安全丢弃和错误原因长度上限。`mvn package` 也在 Docker 构建中成功生成 Spring Boot 可执行 jar。本机复用了 Android Studio 自带的 JDK 21.0.9，并使用校验 SHA-512 后的 Apache Maven 3.10.1 便携包。

```powershell
docker compose up -d --build
python scripts/smoke.py --timeout 180
```

最终增强冒烟结果：正常任务 `499e65f9-7427-4f92-8ba6-3c9d8372e91d` 到达 `COMPLETED`；同键重放、冲突、租户隔离和固定指标检查通过。故意提交的任务 `ef9aa9c1-7b79-4a3a-96ed-ae16dc400ac1` 与 `12f3cb7a-3bf8-41a7-afd9-778df1d13686` 都经 DLQ 转为 `FAILED`；伪造的迟到成功回调返回 `409`，任务保持失败。恢复任务 `e3af9cc4-321c-4f40-a338-3bb0ccddba2c` 随后到达 `COMPLETED`，证明失败预占已释放。脚本七项检查全部为 `true`；主队列、重试队列和死信队列最终消息数均为 0，主队列和死信队列各有 1 个消费者。这些是确定性 mock 功能断言，不是性能基准。

## 环境限制

本轮环境为 Windows 10.0.26200、WSL 3.0.5.0、Linux 内核 6.18.58.1、Docker Engine 29.9.3、Docker Compose 5.7.0。联调中实际发现并修复了两项问题：

1. Spring Boot 4 的 Flyway 自动配置需要 `spring-boot-starter-flyway`；仅添加 `flyway-core` 时不会执行迁移。
2. 本机 `8080` 已被其他程序占用，因此控制面的默认宿主机端口改为 `18080`；容器内部仍为 `8080`。

首次下载基础镜像和 Maven 依赖受网络波动影响，曾出现一次 Maven Central 响应不完整，利用缓存重试后构建成功；一次冷缓存 Worker 依赖安装曾耗时 2,077.8 秒。该耗时反映本机当时的下载网络，不代表平台运行性能。当前没有接入付费模型，也没有执行吞吐、并发、长稳或瞬时网络故障的端到端重试测试；这些数据必须在对应实验真实运行后再记录。
