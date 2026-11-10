# SDK 验证实验

本实验独立验证官方 `a2a-sdk` 与 `mcp` Python SDK，不属于正式业务项目依赖。

## 环境

- Python 3.12.4
- uv 0.11.29
- `a2a-sdk[http-server]==1.3.0`
- `mcp[cli]==2.3.0`
- `pytest==9.2.0`

## 运行

```powershell
uv sync
uv run pytest -q
```

测试会启动真实 MCP Streamable HTTP Server 和真实 A2A JSON-RPC Server，通过官方客户端发现、调用并验证协议结果。实验数据固定为 `get_system_info` 返回值，不连接业务数据库。

## 已验证范围

- A2A Agent Card 路由发现、JSON-RPC 请求、任务响应和协议错误。
- MCP Streamable HTTP 连接、Tool 列表发现、Tool schema 读取和 Tool 调用。
- A2A Agent 内部使用官方 MCP `Client` 完成 Tool 发现与调用，并将结果通过 A2A 返回。

具体版本、官方资料、限制和未验证 API 见项目 `docs/sdk-validation.md`。
