# 需求分析

## 用户与场景

| 用户 | 权限 | 核心目标 |
| --- | --- | --- |
| 管理员 | 用户/角色/Agent/审计管理 | 管理平台和权限 |
| 经营分析师 | 会话、任务、报告、看板 | 用自然语言分析销售、退款和营销 |
| 管理者 | 任务和报告查看 | 获取经营洞察和异常摘要 |

## MVP 流程

登录 → 创建会话 → 提交自然语言问题 → Orchestrator 规划 → A2A 委派 SQL/Analysis/Insight/Report → MCP 安全查询 → SSE 展示进度 → 图表和报告落库 → 历史任务查询。

MVP 覆盖认证 RBAC、会话消息、任务追踪、Text-to-SQL 安全查询、趋势/异常、洞察、报告和历史查询。后续扩展包括多租户、指标治理、更多数据源、审批流和高级预测。

## 前端页面与 API

| 页面 | 主要 API |
| --- | --- |
| 登录页 | `POST /api/v1/auth/login` |
| 分析工作台/AI 对话 | sessions、messages、tasks、task events |
| 分析结果与看板 | reports、dashboards |
| 历史任务 | sessions、tasks、reports |
| 用户与权限管理 | `/me`、`/admin/agents` 及后续用户/角色管理 API |
| Agent 管理 | `/admin/agents` |

## 非功能需求

经营库只读、全链路审计、任务可恢复、API 可观测、敏感字段脱敏、模型密钥环境变量管理。延迟、吞吐和规模目标在 P1 基准测试后锁定。
