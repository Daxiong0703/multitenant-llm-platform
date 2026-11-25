# 实测报告

本目录保存由仓库脚本真实运行生成的原始结果，以及浏览器验收截图；不手工补造数字。

- `local-mock-load-2026-11-20.json`：Windows 本机 Docker Compose 业务链路、确定性 `mock` 推理、50 个计时任务、并发 2、预热 2 个任务。
- `local-mock-soak-2026-11-22.json`：七服务本地栈、确定性 `mock`、持续 1,800 秒、并发 2、每 5 秒一轮；720 个任务和 120 次健康检查全部成功。
- `admin-ui-task-detail-2026-11-22.png`：新版管理页实际提交任务 `28f4734d…` 后的完成结果弹窗；用于证明 UI 与 API 主链路可用，不是性能报告。
- `gpu-e2e-2026-11-25.json`：控制面、MySQL outbox、RabbitMQ、FastAPI Worker、项目一 Nano-vLLM 服务、RTX 4090 推理与结果回调的真实两条提示功能任务；包含完整请求、状态、模型输出、质量指标和 GPU 运行指标。

前两份 JSON 衡量本地控制面、MySQL、Redis、RabbitMQ、Worker 与 HTTP 轮询组成的平台链路，不包含真实大模型计算。GPU E2E 报告包含真实模型计算，但只有单次两条功能样本，只能证明链路闭环，不能用于宣称平台容量、模型总体质量或调度策略提升。稳定性报告还是限速运行，不能当作峰值吞吐容量。复现命令见 `docs/runbook.md`。
