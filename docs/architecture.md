# 总体架构设计

## 状态

- 本文保留 P0 目标架构；P0 历史验收见 `testing.md`。2026-11-03 P1-STEP-09 校准事实与契约，不表示目标模块已经实现。
- 官方 SDK 已有隔离实验和后端依赖锁定证据，见 `sdk-validation.md`；正式业务集成及未覆盖能力仍待 P3/P4 验证。
- 2026-11-05 已实现真实多 Agent 编排（3 个独立 A2A Agent + 产品维度数据 + 确定性指标），实现说明以 `multi-agent.md` 为准；本文目标描述中与本实现不一致处，以 `multi-agent.md` 为准。

## 架构流

```mermaid
flowchart LR
  UI[Vue 3 工作台] --> API[FastAPI 平台服务]
  API --> ORCH[Agent Orchestrator]
  ORCH --> REDIS[Redis / Celery]
  ORCH --> A2A[A2A 通信层]
  A2A --> PLAN[Planner Agent]
  A2A --> SQL[SQL Agent]
  A2A --> ANA[Analysis Agent]
  A2A --> INS[Insight Agent]
  A2A --> REP[Report Agent]
  SQL --> MC[MCP Client]
  MC --> MS[MCP Server]
  MS --> EDB[(电商经营分析库)]
  API --> REPO[SQLAlchemy Repository]
  REPO --> PDB[(平台业务库)]
  ORCH --> MG[Model Gateway]
  ANA --> INS
  INS --> REP
  REP --> API
```

以上为目标链路，当前尚无公开分析任务入口或正式 Orchestrator。目标中平台应用服务经 Repository 持久化任务和结果，通过 A2A 委派；SQL Agent 只能经 MCP 查询经营库。经营分析 Agent 仅返回受控输出，不直接访问平台业务库。平台数据库是任务状态权威来源；Redis/Celery 如采用仅负责调度，Celery、Outbox 或等效方案由 P5-01 论证，图示不代表已选定实现。

## 模块边界

| 模块 | 责任 | 数据访问 |
| --- | --- | --- |
| FastAPI | 认证、会话、消息、任务、报告、SSE | 平台库 Repository |
| Orchestrator | 计划执行、依赖、重试、取消、状态持久化 | 平台库服务 |
| A2A 层 | Agent Card、Task 委派和状态事件 | 不直连数据库 |
| MCP Server | 经营库连接、权限、SQL AST、安全、只读执行、超时、审计 | 仅经营库 |
| Model Gateway | 统一 OpenAI 兼容模型调用、超时和用量 | 外部模型 API |

## 任务流程（目标，尚未交付）

1. 用户登录后创建会话并提交问题。
2. FastAPI 创建 `agent_tasks` 和首个 `task_steps`，返回 `task_id`。
3. Orchestrator 调用 Planner 生成有依赖的步骤。
4. SQL Agent 通过 MCP 取得 schema、指标定义并执行只读查询。
5. Analysis → Insight → Report 按 A2A Task 依赖执行。
6. 每个状态变更写入任务事件，SSE 以事件 ID 断线恢复。
7. 报告和图表规格落库，前端通过任务/报告 API 读取。

## Agent 统一输入输出（P0 草案，非已实现 schema）

| Agent | 输入 | 输出 | 约束 |
| --- | --- | --- | --- |
| Planner | `question`, `context` | `plan_id`, `steps[]`, `risk` | 不执行 SQL |
| SQL | `question`, `metric_ids`, `filters`, `allowed_tables` | `query_id`, `columns`, `rows`, `row_count`, `provenance` | 只能经 MCP |
| Analysis | `dataset_ref`, `metric_defs` | `metrics`, `series`, `anomalies` | 不生成权限外数据 |
| Insight | `analysis_ref`, `question` | `findings`, `recommendations`, `evidence` | 引用证据 |
| Report | `task_id`, `sections`, `visual_specs` | `report_id`, `format`, `artifact_ref` | 不改变原始指标 |

该表是历史交接草案：Report 输出中的 report_id 不授权 Agent 自行写平台表或分配平台主键；正式输出与平台报告资源关联由 P5-04 确认，分析结果 schema 由 P5-03 确认。其余精确输入输出同样不能从摘要直接推定已批准完整 schema。

## 非功能要求

任务状态可恢复、查询可审计、经营库只读。跨 Agent 版本概念须明确，具体版本体系未定；性能基线与 P8 验收阈值待相应工作包确认，不把本阶段文档检查视为性能测试。

## P1-STEP-09 能力基线（唯一主表）

本表依据静态代码和既有验收记录，不代表本次运行验证。其他文档引用本表，不另建重复能力矩阵。P1-P8 是能力里程碑，历史执行 ID 不重新编号。

| 能力 | 状态 | 事实证据 | 历史映射及后续责任 |
| --- | --- | --- | --- |
| Python/uv/FastAPI、Compose/MySQL/Redis | 已完成（沿用历史） | `../backend/pyproject.toml`、`../backend/src/datainsight/main.py`、`infrastructure.md`、`testing.md` | STEP-02/03；P1 仍待 09/10/11 收尾 |
| 平台 ORM、Alembic、种子与管理员初始化 | 已完成（沿用历史） | `../backend/src/datainsight/models/`、`../backend/alembic/versions/`、`../backend/src/datainsight/cli/init_platform.py` | STEP-04/06；downgrade 实测归 STEP-10 |
| JWT、RBAC、用户管理 | 已完成（沿用历史） | `../backend/src/datainsight/api/dependencies.py`、`../backend/src/datainsight/api/routes/auth.py`、`../backend/src/datainsight/api/routes/users.py`、`testing.md` | STEP-05/07；属于 P2 已有部分能力 |
| 角色管理 | PASS（沿用历史） | `../backend/src/datainsight/api/routes/roles.py`、`../backend/tests/integration/test_role_authorization.py`、`testing.md` | STEP-08 功能及文件级收尾 PASS，不重新打开 |
| SDK 基础通信 | 部分完成 | `sdk-validation.md`、`../backend/pyproject.toml`、`../backend/uv.lock` | STEP-01/02；隔离实验不是正式业务集成 |
| 会话/任务/报告结构 | 部分完成 | `../backend/src/datainsight/models/workflow.py` | 有表映射，不等于状态机、持久结果或 API 完成；P2/P5 承接 |
| Repository、会话 API、任务查询/提交/SSE | 未完成 | `../backend/src/datainsight/repositories/__init__.py` 为占位；`main.py` 仅注册 health/auth/users/roles | P2-01/02/03A/B/C |
| 模型 Gateway、七个经营 MCP Tool | 未完成正式集成 | `../backend/src/datainsight/integrations/llm/__init__.py`、`../backend/src/datainsight/integrations/mcp/__init__.py` 为占位 | P3-01～05 |
| 可信 Agent、A2A 映射及管理 | 未完成正式集成 | `../backend/src/datainsight/integrations/a2a/__init__.py` 为占位；SDK 实验另见报告 | P4-01～03 |
| 多 Agent 编排、持久结果与报告闭环 | 未完成 | `../backend/src/datainsight/agents/__init__.py`、`../backend/src/datainsight/orchestration/__init__.py` 为占位 | P5-01～05 |
| 全链路治理、前端、交付 | 未完成整体交付 | `project-roadmap.md`，不以规划描述推断实现 | P6/P7/P8；已有审计 helper 不等于完整治理 |
| 对象共享、业务时区、版本细则 | 未知/待决策 | 路线图未决设计及下表 | 相应后续工作包，不能推定已批准 |

## 契约追踪与责任基线

本表记录已批准规划语义、当前事实与设计责任，不新增依赖边。精确字段、枚举、算法和迁移由后续工作包设计。

| 契约主题 | 当前事实 | 已批准规则 | 未决问题 | 后续责任工作包 | 本阶段验收条件 |
| --- | --- | --- | --- | --- | --- |
| 状态语义 | Task/Step/Report 为字符串状态；无运行时任务状态机 | completed 须必需步骤成功、最终结果耐久保存并可授权读取；报告状态独立 | 枚举、原子转换、事件流关闭 | P2-02/03A/B、P5-01/04/05 | 执行、结果与报告不混同；具体规则见 API 文档 |
| 平台 ID/远端 ID | 平台 task/step 为 CHAR(36)，报告/事件为 BIGINT；未实现远端映射 | 平台 task/step/attempt 不默认等于远端 A2A Task；correlation ID 用于追踪，不替代资源身份 | 映射存储、attempt 表达、BIGINT 接口表示 | P2-02/03A、P4-02 | 不宣称共享同一个 ID；关联设计留后续 |
| 幂等 | task 幂等键有唯一约束；启用/角色集合替换有业务幂等；无全局请求键处理 | 不把唯一约束或局部幂等视为公开提交已可靠执行 | 键作用域、冲突、有效期、并发 | P2-02/03C、P5-01/04 | 区分结构、局部实现和目标机制 |
| 认证与权限 | JWT/get_current_user/require_permission 已实现 | 身份认证、角色权限和对象授权分别校验；保留现有接口行为 | 新资源的精确权限契约 | P2 各 API、P4-03、P5-04、G6-A | 不改变当前 RBAC，不把预置 code 当作接口完成 |
| 对象授权 | 会话、任务、报告完整业务授权未实现 | 权限 code 不等于所有对象访问权 | 管理员/管理者跨用户读取与共享范围未定 | P2-01/03A、P5-04；G6-A 负责审计数据范围 | 未知明确登记，不制定跨用户规则 |
| 时区 | 文档约定 UTC；MySQL DATETIME(6) 不带时区，JWT 使用 UTC | 保留 UTC 存储基线 | 连接时区端到端保障、业务日期边界、默认业务时区与展示转换 | STEP-11 运行基线；P3-02 业务时区；P7-02 展示 | 不把约定当成运行验证，不决定默认业务时区 |
| API 版本 | 当前路由 /api/v1；认证响应 contract_version=v1，管理响应不统一包含该字段 | 记录现有格式，不以文档改写兼容行为 | API 演进和数据结构版本兼容细则 | P2 各 API、P4-03、P5-04 | 区分路径版本与数据结构版本，不新增编号体系 |
| 分析结果版本 | TaskStep.output 可存 JSON，无完整版本化结果业务能力 | 完成结果须可定位、耐久、可授权读取 | schema、版本表达、上限、保留/过期、失败与部分输出 | P2-02/03A、P5-03 | 定义责任，不提前设计存储结构 |
| 报告版本 | Report 有 content/status，尚无正式报告 API | 报告绑定确定的分析结果版本；报告失败不回退分析成功 | 报告版本表达、产物与重试兼容 | P5-04；P5-05 闭环验收 | 不混淆分析结果版本和报告版本 |

### 兼容与实施边界

文档纠偏不改变现有接口；目标与代码不一致时记录差距，不能把候选方案写成正式契约。数据库迁移验证归 STEP-10，异步资源生命周期归 STEP-11；三项均验收才构成 BASE。本阶段不修改路线图、代码、测试、迁移或依赖，不连接服务。SDK 未验证能力由 P3/P4 承接；性能目标归 P8；`backendsrc/` 与 Git 历史缺失单独治理，不清理或补造记录。

非白名单 `requirements.md` 仍保留 `/me`、后续用户/角色 API 和 P1 性能基准等历史描述；以当前 API 文档与本表区分事实，后续如需同步该文件必须另获授权。本阶段不覆盖该原文，也不据此扩大范围。

### ADR 必要性判断

已查阅 `decisions/2026-10-31-p0-boundaries.md` 和 `decisions/2026-10-31-rbac-seed-identifiers.md`。前者的统一 ID 表述在本文与协议文档中澄清为关联追踪，不是共享主键；保留 ADR 历史原文。已批准的状态不变量来源为路线图，本次没有新增架构选择，无需重复创建 ADR。未决的派发、对象共享、时区或版本方案不能写成已决定 ADR；以后确有必要时先确认再新增。
