# 可观测性与配额对账

本项目的本地监控完全使用开源组件，不需要云监控账号或付费 API。`docker compose up -d` 会同时启动 Prometheus 和 Grafana，并自动加载数据源与仪表盘。

## 本地入口

| 内容 | 地址 | 用途 |
|---|---|---|
| Grafana 仪表盘 | `http://127.0.0.1:3000/d/llm-platform/multi-tenant-llm-platform` | 演示和总览 |
| Prometheus | `http://127.0.0.1:9090` | 查询原始时间序列和抓取目标 |
| 控制面指标 | `http://127.0.0.1:18080/actuator/prometheus` | Spring Boot/Micrometer 指标 |
| Worker 指标 | `http://127.0.0.1:8000/metrics` | Python Worker 指标 |

Grafana 在本地开发编排中允许匿名只读访问，方便演示。管理员用户名和密码来自 `.env` 的 `GRAFANA_ADMIN_USER`、`GRAFANA_ADMIN_PASSWORD`。共享部署前必须关闭匿名访问、修改密码并放到受控网络中。

## 业务指标

控制面通过 Micrometer 输出：

- `llm_tasks_submitted_total`、`llm_tasks_completed_total`、`llm_tasks_failed_total`：事务提交后的任务计数。
- `llm_task_lifecycle_seconds`：任务从创建到终态的直方图，可在 Prometheus 中计算 p50/p95。
- `llm_tasks_active`：MySQL 中 `QUEUED`、`DISPATCHED` 任务数。
- `llm_quota_reserved`：Redis 配额集合中的任务数。
- `llm_outbox_pending`：尚未确认发布的 outbox 数量。
- `llm_quota_reconciliation_added_total`、`removed_total`、`errors_total`：配额自动修复的恢复、清理和错误计数。

Worker 不引入额外 Python 依赖，直接输出 Prometheus 文本格式：

- `llm_worker_tasks_total{outcome=...}`：完成、重试、永久失败、重试耗尽等执行结果。
- `llm_worker_items_total`：已处理的批内样本数。
- `llm_worker_task_processing_seconds_count/sum`：Worker 处理次数与累计时长。
- `llm_worker_tasks_inflight`：当前正在执行的任务数。
- `llm_worker_consumer_ready`：RabbitMQ consumer 是否就绪。

这些数据用于平台链路运维。默认 `mock` 后端没有真实模型计算，不能把这些指标称为 LLM tokens/s、TTFT 或模型吞吐。

当前计数器是进程内指标，服务重启后从 0 重新累计；MySQL 中的任务记录才是持久事实。因此仪表盘适合观察当前运行窗口，跨重启审计应查询数据库或接入长期指标存储。

## MySQL/Redis 配额对账

MySQL 是任务状态的事实来源，Redis 是可过期的并发配额缓存。控制面默认每 10 秒进行一次保守对账：

1. MySQL 中仍为 `QUEUED` 或 `DISPATCHED`、但 Redis 缺失的任务会被补回。
2. Redis 中仍有记录、且 MySQL 已明确为 `COMPLETED` 或 `FAILED` 的任务会被移除。
3. Redis 中存在但 MySQL 暂时查不到的未知任务不会立即删除，避免与尚未提交的创建事务竞争；它最终由 TTL 兜底。

间隔可通过 `QUOTA_RECONCILE_DELAY_MS` 和 `QUOTA_RECONCILE_INITIAL_DELAY_MS` 调整。开发环境可执行真实漂移实验：

```powershell
python scripts/reconciliation_check.py --timeout 90
```

脚本会停止 Worker，故意删除一个活动任务的 Redis 配额并等待自动恢复；任务完成后再故意写入残留配额并等待自动清理。无论脚本成功与否，最后都会尽力重新启动 Worker。

## 常用 PromQL

```promql
sum(llm_tasks_active)
sum(llm_quota_reserved)
sum(llm_outbox_pending)
sum(rate(llm_tasks_completed_total[5m]))
histogram_quantile(0.95, sum by (le) (rate(llm_task_lifecycle_seconds_bucket[5m])))
sum by (outcome) (rate(llm_worker_tasks_total[5m]))
sum(rate(llm_worker_task_processing_seconds_sum[5m]))
  / clamp_min(sum(rate(llm_worker_task_processing_seconds_count[5m])), 1e-9)
```

如果仪表盘没有数据，先在 Prometheus 的 `Status -> Target health` 确认 `control-plane` 和 `worker` 都为 `UP`，再检查两个原始指标地址是否能打开。
