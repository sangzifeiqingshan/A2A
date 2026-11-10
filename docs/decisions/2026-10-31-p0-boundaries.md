# P0 核心边界决策

## 背景

平台自身数据和电商经营分析数据需要不同的权限和审计边界。

## 决策

Backend 通过 SQLAlchemy Repository 访问平台业务数据库；经营分析 Agent 不得直连经营数据库，统一经 MCP Server 使用只读、安全检查、超时和审计能力。A2A 负责 Agent 委派与 Task 生命周期，MCP 负责经营数据工具访问；普通 HTTP JSON 不替代协议。

## 影响

平台表和经营表分离，MCP Server 成为经营库唯一入口；API、Agent schema、A2A Task 和 MCP Tool 通过统一 ID 与版本契约对齐。

## 待验证

官方 A2A/MCP SDK 的版本、Agent Card schema、Task 状态枚举和 Tool 注册 API 在 P1 实际验证后补充。
