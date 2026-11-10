# Enterprise DataInsight Backend

这是 Enterprise DataInsight 的 Python 3.12 后端工程。当前已有配置、日志、健康检查、平台 ORM/Alembic、JWT/RBAC、种子 CLI、用户和角色管理 API。启动不自动迁移或 seed；数据库 Engine/Session 工厂已在依赖模块创建，不代表已建立连接，资源生命周期完善归 P1-STEP-11。完整能力事实与后续差距见 `../docs/architecture.md`，历史验收见 `../docs/testing.md`。

## 环境与安装

```powershell
uv sync
```

复制 `.env.example` 为 `.env` 后按需调整。示例值不是有效的生产凭据。

MySQL 宿主端口默认 `13306`、Redis 宿主端口默认 `16379`，用于避开常见本机端口占用；容器间连接应使用服务名和容器标准端口。认证和管理 API 会访问平台库；经营分析 Agent 不得直接访问平台库，经营库访问须经 MCP。本次文档校准没有连接这些服务。

## 启动

```powershell
uv run uvicorn datainsight.main:app --reload
```

打开 `http://127.0.0.1:8000/health`，健康检查只表示应用进程可用。

## 检查与测试

```powershell
uv run pytest
uv run pytest -m integration
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv lock --check
```

默认 `uv run pytest` 排除 `integration` 标记测试。运行集成测试前，需要使用 `.env` 或环境变量提供可用的 MySQL 和 Redis，并确保服务已启动；除连通性检查外，还包括真实认证、种子、用户和角色管理测试，可能在隔离事务或测试记录上执行写入，不能将它们视为只读命令。完整运行验收应分别执行普通和集成测试，详见 `../docs/testing.md`。

当前没有正式会话/任务/报告 API、经营分析 Agent、Model Gateway、A2A/MCP 业务集成或 Orchestrator；SDK 隔离实验不代表正式能力交付。`/api/v1/auth/login`、`/api/v1/auth/me`、用户和角色 API 的实际契约见 `../docs/api-contract.md`。Repository 仍是数据访问抽象层的待实现部分，不是资源市场。

P1-STEP-09 仅做文档校准，本次不运行上述命令；STEP-10 的独立测试库迁移往返和 STEP-11 的资源生命周期工作尚未执行。历史 STEP-01～08 编号和验收保持不变，本次不更新路线图或启动后续工作包。
