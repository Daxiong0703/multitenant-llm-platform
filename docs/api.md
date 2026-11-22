# API 与消息契约

## 提交任务

```http
POST /api/v1/tasks
X-Api-Key: dev-tenant-key
Idempotency-Key: demo-001
Content-Type: application/json
```

```json
{
  "model": {
    "backend": "mock",
    "model": "deterministic-echo",
    "scheduler_policy": "upstream"
  },
  "generation": {"max_tokens": 32, "temperature": 0.0},
  "evaluation": {"metrics": ["exact_match", "token_f1"]},
  "items": [
    {
      "item_id": "hello",
      "prompt": "Hello, world!",
      "reference": "hello world"
    }
  ]
}
```

成功返回 `202 Accepted` 和任务视图。每批 1–100 条，`item_id` 在批内必须唯一。相同租户、相同幂等键、相同请求会返回原任务；请求不同则返回 `409 Conflict`。

`backend` 支持 `mock`、`openai_compatible` 和 `nano_vllm`。只有 `nano_vllm` 可以把 `scheduler_policy` 设为 `latency` 或 `balanced`；其他后端必须使用默认 `upstream`。锁定的 Nano-vLLM 不允许温度为 0，因此该后端要求 `temperature > 1e-10`。

## 查询任务

```http
GET /api/v1/tasks/{task_id}
X-Api-Key: dev-tenant-key
```

只有任务所属租户能查到记录。终态 `COMPLETED` 包含预测、单条指标、聚合指标和结果摘要。

Nano-vLLM 预测还会包含运行信息：

```json
{
  "item_id": "hello",
  "text": "model output",
  "metrics": {"exact_match": 0.0, "token_f1": 0.5},
  "runtime": {
    "scheduler_policy": "latency",
    "prompt_tokens": 12,
    "output_tokens": 8,
    "ttft_ms": 42.7,
    "mean_itl_ms": 18.4,
    "elapsed_ms": 171.5,
    "peak_kv_blocks": 23
  }
}
```

上面数字只是字段形状示例，不是性能数据。实际值必须来自当次 GPU 运行；`mock` 和 OpenAI-compatible 结果的 `runtime` 为 `null`。

## 分页查询任务

```http
GET /api/v1/tasks?status=COMPLETED&page=0&size=20
X-Api-Key: dev-tenant-key
```

`status` 可省略，或使用 `QUEUED`、`DISPATCHED`、`COMPLETED`、`FAILED`。`page` 从 0 开始，`size` 范围是 1–100。返回任务摘要、当前页参数和租户范围内的总数；列表不会返回可能很大的请求与结果 JSON。另一个租户看不到这些摘要。

## 队列消息

控制面发送 `schema_version=1` 的任务信封。正式 JSON Schema 位于：

- `contracts/task-envelope.schema.json`
- `contracts/task-result.schema.json`

Worker 采用 `extra=forbid`，未知字段、错误 UUID、重复 `item_id`、越界生成参数或任意回调地址都会拒绝。

## 内部结果回调

```http
POST /internal/v1/attempts/results
X-Worker-Token: <internal token>
Idempotency-Key: <attempt_id>
```

控制面校验：

- `Idempotency-Key` 等于消息中的 `attempt_id`；
- 任务、租户和当前尝试一致；
- 预测条目与原请求同序同 ID；
- 指标名和值与原请求一致且位于 0–1；
- Nano-vLLM 结果必须携带有限、非负且策略一致的运行指标；其他后端不能伪造该字段；
- 相同完成结果可以重放，不同摘要返回冲突。
- 已进入 `FAILED` 的任务拒绝迟到成功回调，终态不会被覆盖。

该接口只供 Worker 使用，不应暴露给普通租户客户端。
