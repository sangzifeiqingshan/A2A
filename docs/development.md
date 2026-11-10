# 开发规范

## 环境

- 后端目录：`backend/`
- Python 3.12 系列，项目由 `backend/.python-version` 固定为 `3.12`
- 已验证环境：Python 3.12.4、uv 0.11.29（Windows x86_64）
- 依赖必须锁定并提交锁文件
- 配置从 `.env` 读取，并提供 `.env.example`

## 后端结构

`backend/src/datainsight/` 使用 src 布局，当前包含 `api/routes`、`core`、`models`、`schemas`、`services`、`repositories`、`agents`、`orchestration` 和 `integrations/{a2a,mcp,llm}`。已实现认证/JWT/RBAC、用户与角色管理、平台 ORM 和种子 CLI；Repository、agents、orchestration 和正式协议/模型集成仍为占位。完整能力矩阵仅维护于 `architecture.md`，目录或模型存在不代表业务完成。

## 交接与编码

每个任务交接必须包含任务 ID、目标、输入输出契约、文件、依赖、验收条件和测试要求。跨 Agent 设计冲突提交主 Agent 协调。源码使用 UTF-8 无 BOM，中文优先直接保存；Unicode 转义按实际用途判断，详见根目录 `AGENTS.md`。

## 提交前检查

P0 确定双数据库边界；平台与远端 ID 应关联追踪而非默认相同，精确状态机及映射归后续工作包。P1-STEP-01 在隔离实验中验证了官方 SDK 通信；P1-STEP-02 有正式后端安装/导入历史记录，锁定 `a2a-sdk[http-server]==1.3.0` 和 `mcp[cli]==2.3.0`。依赖由 `backend/pyproject.toml` 管理，精确解析版本由 `backend/uv.lock` 锁定。SDK API 变更仍须基于实际锁定版本验证；本次未重新导入或运行验证。

## 本地开发命令

以下命令从 `backend/` 执行：

```powershell
uv sync
uv run uvicorn datainsight.main:app --reload
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv lock --check
```

`.env.example` 仅提供开发占位值；真实密钥不得提交。`/health` 只表示应用进程可用。

基础设施使用根目录 `docker-compose.yml`，变量用途、容器操作和连接测试见 `docs/infrastructure.md`。当前宿主机端口为 MySQL `13306`、Redis `16379`，Backend 配置必须与根 Compose 环境一致。

平台业务库 ORM 使用 SQLAlchemy 2.x 异步 `AsyncSession`；迁移由 Alembic async 环境执行。模型位于 `backend/src/datainsight/models/`，迁移位于 `backend/alembic/versions/`。模型不调用 `Base.metadata.create_all()`。

认证配置位于 `backend/.env.example`：设置至少 32 字符的随机 `JWT_SECRET_KEY`，并按部署配置 `JWT_ISSUER`、`JWT_AUDIENCE` 和 `JWT_ACCESS_TOKEN_MINUTES`。算法固定为 `HS256`；生产环境启动会拒绝空/弱/示例密钥。不要将示例密钥直接用于生产。

认证逻辑位于 `backend/src/datainsight/core/security.py`，路由依赖位于 `backend/src/datainsight/api/dependencies.py`。密码使用 Argon2id；API 登录当前以 username 为凭据。RBAC 使用平台业务库的用户、角色、权限关联表。P1-STEP-06 通过显式 CLI 初始化基础角色、权限和管理员；不会在应用启动时自动执行。先在 `backend/.env` 安全设置 `INITIAL_ADMIN_USERNAME` 与至少 12 位的 `INITIAL_ADMIN_PASSWORD`，再运行：

```powershell
uv run python -m datainsight.cli.init_platform status
uv run python -m datainsight.cli.init_platform seed
```

状态检查只读。seed 可重复运行，不重置已存在管理员密码，不提升已有普通用户，不覆盖已有定义或删除人工授权；发现冲突时事务回滚并返回非零状态。当前用户模型没有 email 字段，初始化以 username 为唯一身份。

提交前必须执行并记录适用的 Ruff、Mypy、前端类型检查、Alembic 检查、单元测试、协议集成测试和安全测试。

用户管理 API 位于 `backend/src/datainsight/api/routes/users.py`，业务规则位于 `backend/src/datainsight/services/user_management.py`。所有接口要求 `user:manage`；角色分配采用完整替换语义，管理员集合变更使用 MySQL advisory lock，审计由统一 Service helper 写入平台库。

角色管理 API 位于 `backend/src/datainsight/api/routes/roles.py`，业务规则位于 `backend/src/datainsight/services/role_management.py`。所有接口要求 `role:manage`；内置角色和已关联角色不可删除，删除与用户角色变更复用 `datainsight-user-admins` advisory lock。角色 CRUD 不修改 role_permissions，审计写入平台业务库。

## P1-STEP-09 契约校准与后续交接

能力矩阵和契约追踪仅维护于 `architecture.md`；接口事实见 `api-contract.md`，存储差距见 `database.md`，协议验证边界见 `protocol.md`。现有行为与目标不符时记录差距，不用文档单方面改变接口。全局幂等键、统一版本封装、跨组件追踪和任意排序并非当前已有能力。

保留 UTC 存储约定，但业务默认时区、日期边界尚未决定；API 路径版本、数据结构版本、分析结果版本、报告版本分别记录，不引入新编号体系。角色权限不等于对象授权，管理员/管理者跨用户读取范围仍待设计。

历史 STEP-01～08 编号与验收不变，STEP-08 PASS 不代表 P2 全部关闭。STEP-09 只校准文档；迁移往返验证归 STEP-10，异步资源生命周期归 STEP-11，三项验收才形成 BASE。后续按路线图 DAG 和单独授权准入，本阶段不改变依赖。无 Git 历史和 `backendsrc/` 残留保留证据限制，不自行清理或初始化 Git。

ADR 已检查现有双库边界与角色标识决策，本次仅同步已批准语义，无新增选择，不新增 ADR。以后确有关键决策且确认必要后才新增，不修改历史 ADR。本阶段仅修改任务书文档白名单，不运行上述开发、测试或迁移命令；独立审查及文件范围检查见 `testing.md`。
