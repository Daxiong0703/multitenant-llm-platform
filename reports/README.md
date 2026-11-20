# 实测报告

本目录只保存由仓库脚本真实运行生成的原始结果，不手工补造数字。

- `local-mock-load-2026-11-20.json`：Windows 本机 Docker Compose 五服务、确定性 `mock` 推理、50 个计时任务、并发 2、预热 2 个任务。

该报告衡量控制面、MySQL、Redis、RabbitMQ、Worker 与 HTTP 轮询组成的平台链路，不包含真实大模型计算，不能用于宣称 LLM tokens/s、TTFT 或模型服务容量。复现命令见 `docs/runbook.md`。
