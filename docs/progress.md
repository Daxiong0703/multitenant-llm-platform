# 实现进度与验证记录

记录日期：2026-11-18（Asia/Shanghai）。

| 部分 | 实现状态 | 本轮验证 | 结论 |
|---|---|---|---|
| FastAPI 契约、指标、处理器、内部 API | 已实现 | Python 3.11.9 隔离虚拟环境运行 9 个测试并执行 `pip check` | 9/9 通过，0.091 秒；依赖无损坏 |
| `mock` 推理适配器 | 已实现 | 固定样例 | 仅验证链路，不是 LLM |
| OpenAI-compatible 适配器 | 已实现 | 未连接外部服务 | 待真实接口验证 |
| RabbitMQ 消费、重试、DLQ、手动 ack | 已实现 | RabbitMQ 4.1 实际启动，任务消息被消费并回写 | 基本 broker 闭环通过；故障注入待测 |
| JSON Schema | 已生成 | Worker 测试、消息消费和结果回调实际使用 | 当前契约可用；CI 仍负责检查生成漂移 |
| Spring Boot 控制面 | 已实现 | JDK 21.0.9 + Maven 3.10.1，6 个 JUnit 测试 | 6/6 通过，`BUILD SUCCESS` |
| MySQL Flyway 迁移 | 已实现 | MySQL 8.4 实跑 V1、V2 | 两次迁移均成功，历史表记录 `success=1` |
| Redis Lua 配额 | 已实现 | Redis 7.4 参与两次真实任务提交 | 冒烟链路通过；并发压测待做 |
| Docker Compose 五服务 | 已实现 | Docker 29.9.3 / Compose 5.7.0 / WSL2 实跑 | 五服务启动，基础设施与 Worker 健康 |
| `scripts/smoke.py` | 已实现 | 实际提交并完成任务，增加幂等和租户隔离断言 | 四项端到端断言全部通过 |

## 已运行命令

```powershell
cd worker
python -m unittest discover -s tests -v
```

隔离虚拟环境按 `pyproject.toml` 安装完整依赖后，实际输出摘要为 `Ran 9 tests in 0.091s`、`OK`，`pip check` 报告 `No broken requirements found`。根据 Starlette 当前测试客户端要求，开发依赖已锁定 `httpx2 2.16.2`；生产 Worker 调外部兼容接口仍使用 `httpx 0.28.1`。

```powershell
cd control-plane
mvn --batch-mode --no-transfer-progress test
```

实际输出摘要：`Tests run: 6, Failures: 0, Errors: 0, Skipped: 0`，`BUILD SUCCESS`，总耗时 37.410 秒。`mvn package` 也在 Docker 构建中成功生成 Spring Boot 可执行 jar。本机复用了 Android Studio 自带的 JDK 21.0.9，并使用校验 SHA-512 后的 Apache Maven 3.10.1 便携包。

```powershell
docker compose up -d --build
python scripts/smoke.py --timeout 180
```

最终完整重建后的增强冒烟结果：任务 `9f7854e9-dc59-48e4-a1ed-efbabb16668f` 到达 `COMPLETED`；同键同请求返回同一任务，同键不同请求返回 `409`，第二个有效租户查询该任务返回 `404`，固定样例指标为 `exact_match=0.5`、`token_f1=0.75`。数据库记录的 `created_at` 到 `completed_at` 间隔是 660,068 微秒；这是单次确定性 mock 功能运行，不是性能基准。outbox 未发布事件数为 0；RabbitMQ 主队列、重试队列和死信队列均无积压，主队列有 1 个活跃消费者。

## 环境限制

本轮环境为 Windows 10.0.26200、WSL 3.0.5.0、Linux 内核 6.18.58.1、Docker Engine 29.9.3、Docker Compose 5.7.0。联调中实际发现并修复了两项问题：

1. Spring Boot 4 的 Flyway 自动配置需要 `spring-boot-starter-flyway`；仅添加 `flyway-core` 时不会执行迁移。
2. 本机 `8080` 已被其他程序占用，因此控制面的默认宿主机端口改为 `18080`；容器内部仍为 `8080`。

首次下载基础镜像和 Maven 依赖受网络波动影响，曾出现一次 Maven Central 响应不完整，利用缓存重试后构建成功；最终重建 Worker 的依赖安装步骤实际耗时 2,077.8 秒。该耗时反映本机当时的下载网络，不代表平台运行性能。当前没有接入付费模型，也没有执行吞吐、并发、长稳或故障注入测试；这些数据必须在对应实验真实运行后再记录。
