# 官方 A2A / MCP SDK 技术验证报告

## 验证环境

- 验证日期：2026-10-31
- Windows x86_64
- Python 3.12.4
- uv 0.11.29

实验目录：`experiments/sdk-validation/`，使用独立 `.venv`、`pyproject.toml` 和 `uv.lock`，未修改正式项目依赖。

## SDK 版本与官方来源

| SDK | 包与版本 | Python | 官方资料 |
| --- | --- | --- | --- |
| A2A Python SDK | `a2a-sdk[http-server]==1.3.0` | `>=3.10` | [PyPI](https://pypi.org/project/a2a-sdk/)、[Python SDK](https://github.com/a2aproject/a2a-python)、[文档](https://a2a-protocol.org/latest/sdk/python/) |
| MCP Python SDK | `mcp[cli]==2.3.0` | `>=3.10`（官方仓库 README 当前写 Python 3.11+） | [PyPI](https://pypi.org/project/mcp/)、[Python SDK](https://github.com/modelcontextprotocol/python-sdk)、[文档](https://py.sdk.modelcontextprotocol.io/) |

版本通过 PyPI 元数据、`uv add` 实际解析安装、导入和 `uv.lock` 验证。两者均为 PyPI 正式版本；没有使用 alpha、beta、rc 或 dev 版本。

## A2A 验证

已用真实 SDK API：`AgentCard`、`AgentSkill`、`AgentInterface`、`DefaultRequestHandler`、`InMemoryTaskStore`、`create_agent_card_routes`、`create_jsonrpc_routes`、`A2ACardResolver`、`create_client`、`SendMessageRequest` 和 `TaskUpdater`。

结果：Agent Card 发现、JSON-RPC 消息发送、Task 完成响应和未知方法错误均通过。官方示例来源为 [a2a-samples Hello World](https://github.com/a2aproject/a2a-samples/tree/main/samples/python/agents/helloworld)。

## MCP 验证

已用真实 SDK API：`MCPServer`、`@server.tool()`、`run_streamable_http_async`、`Client`、`list_tools`、`Tool.input_schema` 和 `call_tool`。`get_system_info` Tool 通过 Streamable HTTP 被发现、读取 schema 并调用成功。

MCP 2.x 的旧 `mcp.server.fastmcp` 导入路径会给出迁移提示；本实验采用官方 MCP 2.x `MCPServer`/`Client` API。官方 README 推荐 `uv add "mcp[cli]"`，并说明 Streamable HTTP 适合独立服务部署，stdio 适合本地进程场景。

## A2A + MCP 集成

A2A Agent Executor 内部使用官方 MCP `Client` 连接 Streamable HTTP MCP Server，发现 `get_system_info`，调用 Tool，再将结构化结果作为 A2A artifact 返回。该流程未使用 Mock 协议或自定义 HTTP JSON。

## 测试结果

命令：`uv run pytest -q`

结果：3 passed，0 failed，0 skipped。测试覆盖 MCP Tool 发现/schema/调用、A2A Card/消息/Task 响应、A2A Agent 内部 MCP 调用以及协议错误响应。

## 能力结论

- A2A Agent Card、JSON-RPC、Task 处理：SDK 原生支持，业务状态持久化和编排需项目封装。
- MCP Tool 注册、发现、调用和 Streamable HTTP：SDK 原生支持，业务权限、SQL AST、安全边界和审计需项目实现。
- A2A 与 MCP 的组合调用：SDK 提供基础能力，需要项目 Agent Executor/Orchestrator 封装。
- A2A 取消、推送、gRPC、MCP stdio 与更复杂 schema：本步骤未做完整互操作验证，标记待验证。

## 已知限制与影响

当前验证只使用固定实验 Tool，未连接 MySQL、Redis、Model Gateway 或业务数据库。MCP 版本 2.x 的 API 与旧 v1 示例不兼容，正式项目必须以锁定版本的 API 为准。P1 后续应在项目初始化时复用实验依赖锁定策略，并补充真实认证、取消、超时、SQL 安全和协议集成测试。
