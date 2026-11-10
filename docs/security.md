# 安全设计

## 目标安全要求与当前实现边界

以下条目为目标要求，不表示均已交付。JWT/RBAC、用户与角色管理及其审计已有实现；会话/任务/报告对象授权、正式 MCP SQL 安全、限流和全链路审计仍待对应工作包。唯一能力矩阵与契约追踪见 `architecture.md`。

- JWT 身份认证，短时 access token，服务端校验签发者、受众和过期时间。
- RBAC 控制用户、会话、任务、报告和 Agent 管理；数据权限在服务端执行。
- 平台库使用最小权限 Repository；经营库使用只读账号且只由 MCP Server 连接。
- SQL 安全使用 SQL AST 解析与表/列白名单，拒绝 DDL、DML、多语句和危险函数；不依赖正则作为唯一防线。
- 单条查询设置行数、超时和结果大小上限，敏感字段脱敏，所有 Tool 调用写审计日志。
- API 和 MCP 按用户及适用 Tool 限流；租户维度仅在未来多租户扩展中适用，不纳入当前 MVP。失败信息不泄露连接、表和内部 SQL 细节。
- API Key、JWT 密钥、数据库密码只从环境变量读取，不提交真实值。

## P1-STEP-05 认证与 RBAC 实现

- 密码使用 `argon2-cffi` 的 Argon2id。当前 `PasswordHasher` 默认参数为内存 65536 KiB、迭代 3 次、并行度 4；随机盐由库生成。密码和密码哈希均不得写入日志或响应。未知用户登录时使用同参数占位哈希执行校验，统一错误并缩小枚举时序差异。
- Access Token 使用 PyJWT 和固定白名单 `HS256`，包含 `sub`、`iat`、`exp`、`iss`、`aud`、`typ=access`。签名、签发者、受众、过期时间和必需 Claims 均须验证；访问受保护接口时再从平台库读取用户和当前角色权限，不信任 Token 中的权限声明。
- 配置项为 `JWT_SECRET_KEY`、`JWT_ALGORITHM`、`JWT_ISSUER`、`JWT_AUDIENCE`、`JWT_ACCESS_TOKEN_MINUTES`，示例见 `backend/.env.example`。Access Token 默认有效期 30 分钟。密钥至少 32 字符；生产环境启动拒绝空值、短密钥、非 HS256 算法和示例占位密钥。部署必须替换示例值。
- 当前 `users.status=1` 表示启用；禁用或删除用户后，旧 Access Token 在下一次受保护请求时失效。当前未实现 Refresh Token、令牌版本撤销、登录失败限流/锁定和密码重置。
- RBAC 权限代码从 `permissions.code` 查询，经 `user_roles`、`role_permissions` 关联；路由使用 `require_permission(code)` 依赖。`/api/v1/auth/me` 返回用户安全字段及每个角色的权限代码，不返回密码哈希。
- P1-STEP-05 验收时 MySQL 中未发现用户、角色或权限种子数据；P1-STEP-06 已提供独立 seed CLI。管理员 username/password 从 `INITIAL_ADMIN_USERNAME`、`INITIAL_ADMIN_PASSWORD` 读取；当前 User schema 没有 email 字段，因此不支持邮箱冲突检查或邮箱登录。密码长度为 12–256 字符，不要求额外字符组合规则。seed 不覆盖既有用户、密码、角色名称、权限描述或既有授权，冲突会使事务失败并回滚。

### P1-STEP-06 默认授权数据

角色使用稳定 code 与显示名称：

| Role code | 显示名称 | 权限 |
| --- | --- | --- |
| `admin` | 管理员 | 全部下列权限 |
| `analyst` | 经营分析师 | `auth:me`, `session:read`, `session:write`, `task:read`, `report:read`, `dashboard:read` |
| `manager` | 管理者 | `auth:me`, `task:read`, `report:read`, `dashboard:read` |

权限 code 清单：

| Permission code | 状态/用途 |
| --- | --- |
| `auth:me` | 当前用户身份读取 |
| `session:read` | 会话读取 |
| `session:write` | 会话创建/更新 |
| `task:read` | 任务读取 |
| `report:read` | 报告读取 |
| `dashboard:read` | 仪表盘读取 |
| `user:manage` | 用户管理 API 已由 STEP-07 实现 |
| `role:manage` | 角色管理 API 已由 STEP-08 实现 |
| `permission:manage` | 预定义：权限管理，当前无管理 API |
| `agent:manage` | 预定义：Agent 管理，当前无该 API |
| `audit:read` | 预定义：审计记录读取，当前无该 API |

seed 命令：`uv run python -m datainsight.cli.init_platform seed`；只读状态检查：`uv run python -m datainsight.cli.init_platform status`。CLI 使用 MySQL advisory lock 串行执行，并在一个事务中创建基础数据。状态命令不要求管理员密码且不修改数据。seed 需要 `INITIAL_ADMIN_USERNAME` 和 `INITIAL_ADMIN_PASSWORD`，密码不得通过 CLI 参数传入。应用启动不会自动执行 seed。生产首次初始化前必须核对目标数据库、人工配置管理员凭据，再人工运行命令；不要将示例凭据用于生产。

STEP-06 历史验收已在持久化 MySQL 8.4 开发库完成 seed。再次执行两次均为 0 创建、37 跳过；管理员密码哈希前后相同。使用配置凭据真实登录返回 200，`/me`（实际路由 `/api/v1/auth/me`）返回 200，管理员角色及管理权限验证通过。凭据和 Token 未写入日志或文档。以上为历史证据，本次未重跑 seed 或登录。

## P1-STEP-07 用户管理安全

用户管理接口统一使用 `require_permission("user:manage")`。创建用户复用 Argon2id，不接受客户端密码哈希、角色或权限字段；编辑接口只开放 username。启停和角色替换使用 MySQL advisory lock，禁止自禁用、移除最后有效管理员或非管理员授予 `admin` 角色。禁用用户后既有 JWT 通过现有状态检查失效。每次写操作写入平台 `audit_logs`，记录 actor、action、target、result、correlation ID 和必要的 before/after 数据，不记录密码、哈希或 Token。

## P1-STEP-09 授权与存储边界

认证回答当前身份，RBAC 校验权限 code，对象授权决定具体资源是否可读写。不能因为具有 task:read/report:read 或 admin/manager 角色，就推导可读取所有用户的任务和报告。会话、任务、报告共享及跨用户范围尚未形成完整决策，分别归 P2-01、P2-03A、P5-04；本阶段不制定管理员特权或改变既有授权行为。auth:me 的 seed 存在也不代表 `/auth/me` 额外要求该 code，当前路由使用 get_current_user。

Backend 当前可以通过 AsyncSession 访问平台库，Repository 抽象由 P2-01 完善；经营分析 Agent 不直接访问平台库，由平台应用服务保存受控输出。SQL Agent 访问经营库必须经 MCP，SQL 只读、权限、超时、限量、脱敏与审计随 P3 工具验收，不能推迟到 P6 才补安全。

G6-A 是安全可用的审计查询 API 能力门，包含认证、audit:read、数据范围、分页排序、必要脱敏及资源限制；P7-03 只依赖该门，不代表可省略 G6-B 或 P6 其余治理。G6-A 的跨用户审计数据范围仍需其设计确认。

STEP-08 角色接口使用 role:manage，历史逐路由授权与无数据变更证据见 `testing.md`。本次只读查阅实现，不重新验证运行时安全；不连接数据库、Redis 或模型，不调整授权代码或 seed。
