# 实现进度与验证记录

记录日期：2026-11-17（Asia/Shanghai）。

| 部分 | 实现状态 | 本轮验证 | 结论 |
|---|---|---|---|
| FastAPI 契约、指标、处理器、内部 API | 已实现 | 隔离虚拟环境安装完整依赖后运行 9 个测试 | 9/9 通过，0.272 秒 |
| `mock` 推理适配器 | 已实现 | 固定样例 | 仅验证链路，不是 LLM |
| OpenAI-compatible 适配器 | 已实现 | 未连接外部服务 | 待真实接口验证 |
| RabbitMQ 消费、重试、DLQ、手动 ack | 已实现 | `aio-pika 9.6.2` 实际安装、消费者导入成功 | broker 行为待容器联调 |
| JSON Schema | 已生成 | JSON 解析与重新导出 | 待在 CI 检查漂移 |
| Spring Boot 控制面 | 已实现 | JDK 21.0.9 + Maven 3.10.1，6 个 JUnit 测试 | 编译成功，6/6 通过 |
| MySQL Flyway 迁移 | 已实现 | SQL 静态审查 | 待 MySQL 8.4 实跑 |
| Redis Lua 配额 | 已实现 | 静态审查 | 待 Redis 7.4 实跑 |
| Docker Compose 五服务 | 已实现 | YAML 解析 | 本机无 Docker，待端到端运行 |
| `scripts/smoke.py` | 已实现 | Python 语法检查 | 待 Compose 环境实跑 |

## 已运行命令

```powershell
cd worker
python -m unittest discover -s tests -v
```

隔离虚拟环境按 `pyproject.toml` 安装完整依赖后，实际输出摘要为 `Ran 9 tests in 0.272s`、`OK`，`pip check` 也报告无损坏依赖；消费者模块成功导入 `aio-pika 9.6.2`。系统 Python 上同一套测试为 0.058 秒。测试过程中 FastAPI/Starlette 提示未来 `httpx2` 迁移警告，不影响本次通过结果。

```powershell
cd control-plane
mvn --batch-mode --no-transfer-progress test
```

实际输出摘要：编译 18 个主源码和 3 个测试源码；`Tests run: 6, Failures: 0, Errors: 0, Skipped: 0`，`BUILD SUCCESS`。`mvn package` 也成功生成 Spring Boot 可执行 jar。本机复用了 Android Studio 自带的 JDK 21.0.9，并使用校验 SHA-512 后的 Apache Maven 3.10.1 便携包。

## 环境限制

当前 Windows 电脑没有 Docker；Java 没有加入 PATH，但已经找到 Android Studio 的 JDK 21 并完成编译。因此下面两项是下一次真实验收的门槛：

1. `docker compose up -d --build` 启动五个服务并通过健康检查。
2. `python scripts/smoke.py` 完成提交、队列消费、结果回调和查询闭环。

任何吞吐、时延、并发规模或真实模型效果数据都必须在这三项通过后另行测量；当前文档没有编造这些数据。
