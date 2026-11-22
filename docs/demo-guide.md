# 五分钟演示与答辩流程

## 一条命令准备演示

第一次运行会构建镜像并下载依赖：

```powershell
python scripts/demo.py
```

已经构建过时可跳过构建：

```powershell
python scripts/demo.py --skip-build
```

快速模式会启动七个服务、等待控制面、Worker、Prometheus 和 Grafana 就绪，再执行八项端到端断言。完整模式还会执行控制面停机恢复、配额对账漂移实验和 20 任务负载检查：

```powershell
python scripts/demo.py --full --skip-build
```

脚本结束时会打印所有本地入口。它不会自动清理数据或关闭服务，便于继续讲解仪表盘。

## 建议演示顺序

### 第 1 分钟：讲架构

打开 `docs/architecture.md`，沿着“客户端 -> Spring Boot -> MySQL outbox -> RabbitMQ -> FastAPI Worker -> 幂等回调”讲一遍。强调 MySQL 是事实来源、Redis 只做配额、RabbitMQ 提供至少一次投递，不能宣称端到端 exactly-once。

### 第 2 分钟：跑主链路

展示 `scripts/demo.py` 输出中的八项 `true`：幂等重放、冲突保护、租户隔离、评测指标、列表隔离、DLQ 失败、迟到回调保护和失败后配额释放。

### 第 3 分钟：看监控

打开 Grafana 的 `Multi-tenant LLM Platform` 仪表盘，指出：

- 活动任务、Redis 预留和 outbox 待发送量应该回落到 0。
- 任务完成/失败计数说明业务结果。
- 生命周期 p50/p95 反映平台端到端时间。
- Worker outcome、处理时长和 consumer ready 反映执行侧状态。

说明这是确定性 `mock` 平台链路数据，不是真实 LLM 性能。

### 第 4 分钟：讲可靠性

用 `scripts/fault_injection.py` 解释瞬时故障：控制面不可达时回调失败，消息进入 TTL 重试队列；服务恢复后同一任务完成，队列排空。

用 `scripts/reconciliation_check.py` 解释双重故障兜底：Redis 配额即使因网络或进程故障与 MySQL 漂移，周期对账也能修复缺失活动记录和清理明确终态残留。

### 第 5 分钟：讲证据边界

打开 `reports/` 的原始 JSON。只引用真实运行数据，并主动说明：

- `mock` 适配器只验证平台，不代表模型质量或 GPU 性能。
- 当前是单机开发编排，不是跨地域高可用生产集群。
- OpenAI-compatible 适配器已有协议测试，但尚未花费预算连接真实服务商。

## 演示前检查

```powershell
docker compose ps
python scripts/demo.py --skip-build
```

应看到七个服务运行，基础设施、Worker、Prometheus 和 Grafana 为 healthy；快速演示输出 `status: READY`。如果端口被占用，默认使用的是控制面 `18080`、Worker `8000`、Prometheus `9090`、Grafana `3000`、RabbitMQ 管理页 `15672`。
