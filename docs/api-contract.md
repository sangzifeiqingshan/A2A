# API 契约

## 版本与通用约定

路径前缀 `/api/v1`（健康检查为 `/health`）；认证使用 Bearer JWT。当前实现见 `../backend/src/datainsight/main.py`、`api/routes/` 和 `schemas/`：API 中间件生成 request ID，接收 `X-Correlation-ID` 或使用 request ID，响应返回相应头；认证响应含 `contract_version=v1`，用户/角色管理响应不统一包含该字段。HTTP/参数校验错误使用 `{code,message,request_id,correlation_id,details}`，不能据此声称所有运行时异常均已统一封装。

写操作的全局 `X-Idempotency-Key`、跨 A2A/MCP 的追踪透传及统一契约版本封装是目标，当前尚未全局实现。API 版本、数据结构版本、分析结果版本和报告版本是不同概念，不新增版本编号体系。现有接口行为保持兼容；具体演进规则由后续资源工作包设计。平台资源 ID 与远端协议 ID 通过关联追踪，不默认共用主键；关联方案归 P4-02，BIGINT 的后续接口表示仍待设计。

静态差距：当前 `main.py` 的 HTTP 错误处理只专门映射认证、权限、404 和 422，管理路由的 409 虽保留 HTTP 状态，但响应 code 会落入 INTERNAL，不能将目标 IDEMPOTENCY_CONFLICT 当作现有响应。本阶段仅记录，不改变实现或历史 PASS；后续是否修正既有错误映射需单独确认，不能顺带在本阶段修复。

## 核心接口（认证已实现，其余为目标接口）

当前 `main.py` 仅注册 health、auth、users、roles。下列会话、任务、报告、看板和 Agent 接口未实现；权限 code 已预置不代表 API 或对象授权已经完成。能力事实以 `architecture.md` 唯一能力矩阵为准。

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/auth/login` | public | 登录并返回 token |
| GET | `/auth/me` | authenticated | 当前用户 |
| GET/POST | `/sessions` | session:read/write | 会话列表/创建 |
| GET | `/sessions/{session_id}/messages` | session:read | 消息历史 |
| POST | `/sessions/{session_id}/messages` | session:write | 创建分析任务 |
| GET | `/tasks/{task_id}` | task:read | 任务和步骤状态 |
| GET | `/tasks/{task_id}/events` | task:read | SSE 任务事件 |
| GET | `/reports/{report_id}` | report:read | 报告内容和图表规格 |
| GET | `/dashboards/{dashboard_id}` | dashboard:read | 读取 `dashboards.definition` 指定的指标看板 |
| GET/POST | `/admin/agents` | agent:manage | Agent 状态/配置 |

### 用户管理接口（P1-STEP-07）

以下接口均要求 `user:manage` 权限，业务错误沿用统一错误 envelope；用户列表不会返回密码哈希。成功响应以现有 Schema 为准，不保证统一附带 contract_version/correlation_id。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/users` | 分页查询；支持 `page`、`page_size`（最大 100）、`keyword`、`status`、`role_code` |
| GET | `/api/v1/users/{user_id}` | 查询用户详情和角色 code |
| POST | `/api/v1/users` | 创建启用用户并使用 Argon2id 哈希密码 |
| PATCH | `/api/v1/users/{user_id}` | 编辑 username |
| PATCH | `/api/v1/users/{user_id}/enable` | 启用用户，幂等 |
| PATCH | `/api/v1/users/{user_id}/disable` | 禁用用户，保护自禁用和最后有效管理员 |
| GET | `/api/v1/users/{user_id}/roles` | 查询角色 ID、code、name |
| PUT | `/api/v1/users/{user_id}/roles` | 按 `role_codes` 完整替换角色集合，重复集合幂等 |

所有写操作记录审计，不记录密码、哈希或 Token；角色/权限 CRUD、前端和后续业务不属于本阶段。

### 角色管理接口（P1-STEP-08）

以下接口均要求 `role:manage` 权限，只访问平台业务数据库；本阶段不提供角色权限分配或权限 CRUD。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/roles` | 分页查询角色；支持 `page`、`page_size`（最大 100）和 `keyword`（匹配 code/name） |
| GET | `/api/v1/roles/{role_id}` | 查询角色基础信息 |
| POST | `/api/v1/roles` | 创建角色，字段为 `code`、`name`；code 为小写 ASCII 标识符且不可修改 |
| PATCH | `/api/v1/roles/{role_id}` | 仅修改 name，不改变角色关联 |
| DELETE | `/api/v1/roles/{role_id}` | 仅允许删除无用户/权限关联的自定义角色；内置角色返回 409 |
| GET | `/api/v1/roles/{role_id}/users` | 分页查询角色用户，仅返回 id、username、status |

内置角色 code 为 `admin`、`analyst`、`manager`，不可删除。code/name 唯一冲突、关联保护和并发冲突统一返回 409；写操作记录角色审计，不包含认证凭据。

### 认证接口（P1-STEP-05）

`POST /api/v1/auth/login` 使用用户名和密码登录（当前用户模型没有邮箱字段）。

请求：

```json
{"username":"analyst","password":"<password>"}
```

成功响应 `200`：

```json
{"contract_version":"v1","correlation_id":"uuid","access_token":"<signed JWT>","token_type":"bearer","expires_in":1800}
```

登录失败、未提供 Bearer Token、Token 无效/过期、用户禁用或已删除统一返回 `401 AUTHENTICATION_REQUIRED`。登录错误不区分用户名不存在、密码错误和用户禁用。受保护 API 使用 `Authorization: Bearer <access_token>`。

`GET /api/v1/auth/me` 需要认证，返回当前用户及其角色权限：

```json
{"contract_version":"v1","correlation_id":"uuid","id":1,"username":"analyst","status":1,"roles":[{"name":"analyst","permissions":["session:read"]}]}
```

响应不包含密码哈希。已认证但权限不足返回 `403 FORBIDDEN`。认证错误沿用统一 envelope：`{code,message,request_id,correlation_id,details}`。受保护路由通过 `get_current_user` 或 `require_permission(code)` 依赖获取身份/校验权限，不从请求参数接受身份或权限声明。

### 创建分析任务（目标示例，不是可调用接口）

归 P2-03C，依赖 P2-03A、P5-01/02/03 独立验收。提交必须接入真实执行和耐久结果读取，不能接受无限期无人执行的 queued 任务；服务不可用时的拒绝或有界等待策略留该工作包设计。请求中的时区仅为显式示例，不代表默认业务时区已经决定。

`POST /api/v1/sessions/{session_id}/messages`

请求：

```json
{"content":"过去30天退款率最高的商品类别是什么？","context":{"timezone":"Asia/Shanghai"}}
```

响应 `202`：

```json
{"contract_version":"v1","correlation_id":"uuid","task_id":"uuid","session_id":"uuid","status":"submitted","created_at":"2026-01-01T00:00:00Z"}
```

### 查询任务（目标示例，P2-03A）

下列 working/submitted 等为历史示意值，不是已批准完整平台状态枚举，精确 schema 归 P2-02/03A。未来响应必须分别表达执行状态、结果可用性和报告可用性；不能仅凭 completed 判断报告就绪。

```json
{"contract_version":"v1","correlation_id":"uuid","task_id":"uuid","status":"working","steps":[{"step_id":"uuid","agent":"SQL","status":"completed"}],"latest_event_id":"123"}
```

### SSE 事件（目标，P2-03B）

`GET /api/v1/tasks/{task_id}/events`，目标事件字段为 `id`、`event`、`data`；`data` 的版本与追踪语义须保持一致。客户端使用 `Last-Event-ID` 恢复。分析终态不等于整个事件流关闭：后续报告事件、重放和关闭条件由 P2-03B 定义，不能因分析完成静默丢失报告事件。历史终态名称不代表精确事件枚举已经确定。

### 已批准的执行、结果与报告语义

| 概念 | 产生及持久化条件 | 查询与失败边界 |
| --- | --- | --- |
| Agent 执行完成 | 一次远端尝试返回，由平台记录步骤事实；不等于平台任务成功 | 任务详情/事件表达尝试事实，不能把进程内返回当成持久结果 |
| 分析结果已持久化 | 平台服务保存合法结构化结果及来源、版本，重启后可授权读取 | 必需步骤成功且结果保存完成才可将分析任务置为 completed；保存未完成保持非终态，有界重试耗尽记录持久化阶段错误，不冒充 Agent 计算失败 |
| 报告已就绪 | 报告生成、耐久保存、可读取，绑定确定的分析结果版本 | 报告独立资源与状态；结果已保存但报告未生成时分析任务可 completed；报告失败单独处理，不回退分析状态；无报告记录不自动表示失败或生成中 |

SSE 事件在对应持久化提交后发布，恢复以任务/报告查询事实为准。经营分析 Agent 返回受约束输出，平台应用服务负责存储与事务，不授予 Agent 平台库直连权限。

P2-02 定义状态/事件一致性、结果定位、存储上限、保留和过期、失败/部分输出；P2-03A 定义授权读取、响应限制和缺失/过期语义；P5-03 定义分析 schema/来源/版本；P5-04 定义报告状态、版本绑定与读取；P5-05 验证完整闭环。P5-01 统一负责派发和状态转换执行，其他工作包不重复实现。P2-03C 不依赖报告就绪，可与 P5-04 在 P5-03 后并行；完整闭环 P5-05 必须等待 P5-04。

## 错误与契约约束

目标错误分类包括 `401 AUTHENTICATION_REQUIRED`、`403 FORBIDDEN`、`409 IDEMPOTENCY_CONFLICT`、`422 INVALID_INPUT`、`404 NOT_FOUND`、`429 RATE_LIMITED`、`500 INTERNAL`，不表示所有分类均有已实现业务路径。用户/角色当前支持 page/page_size 及各自过滤参数，不提供通用 sort 参数；SSE 重放窗口尚待 P2-03B 设计。业务上的启用或角色集合替换幂等，不等于全局请求键机制；模型幂等键唯一约束也不等于并发提交与可靠派发已实现。

API 不得暴露经营库连接信息或未脱敏 SQL 结果。认证、角色权限与对象授权必须分开；会话、任务和报告的跨用户规则（包括管理员、管理者）仍待相应资源工作包确认，不能从某个权限 code 推导任意对象访问权。涉及契约变更须主 Agent 协调相关 schema，必要且确认后新增 ADR，不强制为所有字段变更创建 ADR。契约追踪矩阵见 `architecture.md`。


## 已实现的会话列表与审计接口（2026-11-06）

### 会话列表

`GET /api/v1/sessions?page=&page_size=`，需要 `session:read`，只返回本人且未过期的会话。

| 字段 | 语义 |
| --- | --- |
| `title` | 由首条用户提问规范化而来：压缩空白、去掉「帮我/请/麻烦」等前缀、超过 28 字截断加省略号 |
| `report_count` | 该会话已持久化的报告数 |
| `last_active_at` | 最近一条消息时间，无消息时等于创建时间 |

排序为 `last_active_at` 倒序，因此「刚追问过的会话」会重新排到最前。整页只执行 3 条聚合查询，不再按会话逐条查询。

### 审计记录

`GET /api/v1/audit-logs?page=&page_size=`，需要 `audit:read`，只返回**当前账号本人**的记录，按时间倒序。

| 字段 | 语义 |
| --- | --- |
| `action` | `analysis.submit` / `analysis.complete` / `analysis.failed`，以及既有的用户与角色管理动作 |
| `resource_type` / `resource_id` | 目标对象类型与标识（分析类为 `task` + 任务 ID） |
| `metadata` | 提交时含 `session_id`、`question_chars`、`correlation_id`；完成时含 `mode`、`agents`；失败时含 `error_code` |
| `created_at` | 事件时间（UTC） |

写入与分析任务在同一事务提交：任务成功则 `submit` 与 `complete` 同时可见，失败则记录 `analysis.failed` 与错误码；幂等重放不会产生重复记录。无 `audit:read` 权限的账号返回 403，前端提示「当前账号没有审计查看权限」，不伪造空列表。


## 异步任务（2026-11-06 实现）

`POST /api/v1/sessions/{session_id}/messages` 增加 `Prefer: respond-async`：

- 带该头：返回 `202 Accepted`，正文为 `TaskDetail`，`status=running`，后台执行分析；同一请求重放（相同 `X-Idempotency-Key`）返回原任务。
- 不带：保持原有同步语义，直接返回终态。

`GET /api/v1/tasks/{task_id}` 增加 `progress`：`stage`（running/completed/failed）、`step_count`、`finished_steps`、`updated_at`。

新增 `POST /api/v1/tasks/{task_id}/cancel`（`session:write`，仅限本人任务）：取消进程内任务；任务以 `ANALYSIS_INTERRUPTED` 收尾。若任务不在本进程执行，返回当前状态并在 `progress.stage` 标注 `not_running_here`，不伪称已取消。

进程启动时会把停留超过 10 分钟的 running 任务标记为 `TASK_STALE`，避免页面永远停在「执行中」。

报告新增字段：`execution_status`（completed/partial/failed，与 `provenance.mode` 分离）、`recommendations`、`metric_issues`、`evidence`；`metrics[]` 增加 `period`、`filters`、`unit`、`evidence_id`。
