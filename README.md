# 多租户大模型批量推理与评测任务平台

状态：**范围已冻结，尚未开始实现。** 按用户要求，先完成并验证 Nano-vLLM 调度项目，再进入本项目。

计划技术栈：Spring Boot、FastAPI、MySQL、Redis、RabbitMQ、Docker Compose。

首版边界：

- Spring Boot：租户、配额、任务、数据集、评测配置与查询 API。
- MySQL：租户隔离后的权威任务状态、幂等键、尝试记录与结果索引。
- Redis：短期状态缓存、限流/配额计数、Worker 心跳。
- RabbitMQ：异步任务投递、显式 ack、失败重试与死信队列。
- FastAPI Worker：批量推理适配器、评测指标、结果分片上传。
- Docker Compose：本地一键启动依赖、服务与可复现实验。

本机当前没有 Docker、Java/Maven、MySQL、Redis 或 RabbitMQ。安装或采用远程开发环境前，不会把本项目描述成已经联调运行。
