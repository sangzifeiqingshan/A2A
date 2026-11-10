# 数据库设计

## 状态与边界

设计部分记录 P0 方案；P1-STEP-04 的平台迁移执行情况沿用历史验收，本阶段未连接数据库复核。Backend 可以访问平台库，目标通过 SQLAlchemy Repository 抽象；当前身份与管理服务使用 AsyncSession，Repository 目录仍为占位，P2-01 承接。经营分析 Agent 不直接访问平台库；SQL Agent 只能通过 MCP 访问经营库，MCP Server 管理经营库只读连接和安全检查。完整能力事实和契约追踪见 `architecture.md`。

## 平台业务数据库

| 表 | 关键字段与类型 | 约束/索引 |
| --- | --- | --- |
| `users` | `id BIGINT PK`, `username VARCHAR(64)`, `password_hash VARCHAR(255)`, `status TINYINT`, `created_at DATETIME(6)`, `updated_at DATETIME(6)` | username 唯一 |
| `roles` | `id BIGINT PK`, `code VARCHAR(64)`, `name VARCHAR(64)`, `created_at DATETIME(6)` | code、name 均唯一；code 是稳定标识，name 是显示名称 |
| `permissions` | `id BIGINT PK`, `code VARCHAR(128)`, `description VARCHAR(255)` | code 唯一 |
| `user_roles` | `user_id BIGINT FK`, `role_id BIGINT FK` | 联合主键，级联删除 |
| `role_permissions` | `role_id BIGINT FK`, `permission_id BIGINT FK` | 联合主键，级联删除 |
| `sessions` | `id CHAR(36) PK`, `user_id BIGINT FK`, `expires_at DATETIME(6)`, `created_at DATETIME(6)` | `(user_id, expires_at)` |
| `messages` | `id BIGINT PK`, `session_id CHAR(36) FK`, `role VARCHAR(16)`, `content JSON`, `created_at DATETIME(6)` | `(session_id, created_at)` |
| `agent_tasks` | `id CHAR(36) PK`, `session_id CHAR(36) FK`, `created_by BIGINT FK`, `status VARCHAR(24)`, `question JSON`, `idempotency_key VARCHAR(128)`, timestamps | `(session_id, created_at)`, status索引，幂等键唯一 |
| `task_steps` | `id CHAR(36) PK`, `task_id CHAR(36) FK`, `agent_name VARCHAR(64)`, `status VARCHAR(24)`, `input JSON`, `output JSON`, `error_code VARCHAR(64)`, timestamps | `(task_id, status)` |
| `step_dependencies` | `step_id CHAR(36) FK`, `depends_on_step_id CHAR(36) FK` | 联合主键，禁止自依赖；持久化步骤依赖关系 |
| `task_events` | `id BIGINT PK`, `task_id CHAR(36) FK`, `event_type VARCHAR(64)`, `payload JSON`, `created_at DATETIME(6)` | `(task_id, id)` |
| `reports` | `id BIGINT PK`, `task_id CHAR(36) FK`, `title VARCHAR(255)`, `content JSON`, `artifact_uri VARCHAR(512)`, `status VARCHAR(24)`, `created_at DATETIME(6)` | `(task_id, created_at)` |
| `dashboards` | `id BIGINT PK`, `owner_id BIGINT FK`, `name VARCHAR(128)`, `definition JSON`, `status VARCHAR(24)`, `created_at DATETIME(6)`, `updated_at DATETIME(6)` | `(owner_id, updated_at)` |
| `audit_logs` | `id BIGINT PK`, `user_id BIGINT FK NULL`, `action VARCHAR(64)`, `resource_type VARCHAR(64)`, `resource_id VARCHAR(128)`, `metadata JSON`, `created_at DATETIME(6)` | `(user_id, created_at)`, append-only |

示例 DDL（仅文档，不执行）：

```sql
CREATE TABLE agent_tasks (
  id CHAR(36) PRIMARY KEY,
  session_id CHAR(36) NOT NULL,
  created_by BIGINT NOT NULL,
  status VARCHAR(24) NOT NULL,
  question JSON NOT NULL,
  idempotency_key VARCHAR(128) NOT NULL UNIQUE,
  created_at DATETIME(6) NOT NULL,
  updated_at DATETIME(6) NOT NULL,
  INDEX ix_tasks_session_created (session_id, created_at),
  INDEX ix_tasks_status (status)
);
```

迁移将状态存为非空 `VARCHAR`，具体业务枚举和值尚未由文档定义，不声称数据库已实施枚举约束。时间字段使用 `DATETIME(6)`，该类型本身不带时区；应用层必须统一传入 UTC。审计日志表没有更新/删除触发器，append-only 是待实现的应用层策略。`step_dependencies` 的 CHECK 只禁止一步依赖自身，不阻止跨多行的循环依赖，完整 DAG 环检测待任务编排服务实现。结构变更由 Alembic 管理。

## P1-STEP-04 实际落地

- Revision：`5e0b915b80a9`，创建 14 张平台表，另含 Alembic 自身的 `alembic_version` 元数据表。
- 所有模型使用显式主键、外键、唯一约束和命名索引；JSON 字段映射为 MySQL JSON；时间字段为 `DATETIME(6)`。
- 数据库默认创建时间使用 `CURRENT_TIMESTAMP(6)`；`updated_at` 更新由 SQLAlchemy 发出更新语句时维护，不是 MySQL `ON UPDATE` 列属性。
- `step_dependencies` 有双外键和直接自依赖 CHECK；唯一约束、索引和外键已在 MySQL 8.4.13 核实。
- `artifact_uri`、`task_steps.input/output/error_code/started_at/finished_at` 可空；其余按模型显式 `nullable` 和默认值定义。
- 初始迁移没有创建任何电商经营分析表。

P1-STEP-06 revision `7a4c2f1d9e10` 为 `roles` 增加 `code VARCHAR(64) NOT NULL UNIQUE`，保留现有 `name` 和关联关系。迁移对升级前的角色按主键回填 `legacy-<id>`，不删除或覆盖已有记录。`roles` 当前没有 description/status 字段，本阶段不增加这些字段。

重建和变更命令需从 `backend/` 执行：

```powershell
uv run alembic current
uv run alembic upgrade head
uv run alembic check
```

执行迁移前必须核对 `MYSQL_DATABASE` 指向平台业务库，并确认已有表不会冲突。不得通过删除数据卷或数据库重置来处理迁移差异。

## 电商经营分析数据库

| 表 | 关键字段与类型 | 约束/索引 |
| --- | --- | --- |
| `customers` | `id BIGINT PK`, `external_id VARCHAR(64)`, `status VARCHAR(16)`, `created_at DATETIME(6)` | external_id 唯一 |
| `categories` | `id BIGINT PK`, `parent_id BIGINT NULL FK`, `name VARCHAR(128)` | parent 索引 |
| `products` | `id BIGINT PK`, `category_id BIGINT FK`, `sku VARCHAR(64)`, `price DECIMAL(18,2)`, `status VARCHAR(16)` | sku 唯一，category 索引 |
| `orders` | `id BIGINT PK`, `customer_id BIGINT FK`, `status VARCHAR(16)`, `ordered_at DATETIME(6)`, `paid_at DATETIME(6) NULL` | `(customer_id, ordered_at)`, status/time |
| `order_items` | `order_id BIGINT FK`, `product_id BIGINT FK`, `quantity INT`, `unit_price DECIMAL(18,2)` | 联合主键，数量大于 0 |
| `refunds` | `id BIGINT PK`, `order_id BIGINT FK`, `amount DECIMAL(18,2)`, `status VARCHAR(16)`, `refunded_at DATETIME(6)` | order/time |
| `campaigns` | `id BIGINT PK`, `name VARCHAR(128)`, `start_at DATETIME(6)`, `end_at DATETIME(6)`, `budget DECIMAL(18,2)`, `status VARCHAR(16)` | 时间范围约束 |
| `campaign_orders` | `campaign_id BIGINT FK`, `order_id BIGINT FK` | 联合主键 |

核心口径（P0 目标，正式指标基线由 P3-02 确认）：GMV 为已支付且未取消订单明细金额；净销售额 = GMV - 已批准退款；订单数按已支付订单去重；客单价 = GMV / 订单数；退款率 = 已批准退款金额 / GMV。指标版本、业务时区和日期边界归 P3-02，本阶段不指定默认业务时区。

建议模拟规模：客户 10 万、商品 1 万、订单 100 万、明细 300 万、退款 10 万、活动 500；最终以性能基准调整。
# P1-STEP-08 角色管理数据库影响

角色管理 API 复用现有 `roles`、`users`、`user_roles`、`role_permissions` 和 `audit_logs` 表。本阶段没有新增字段、索引、外键或 Alembic migration；删除保护在服务事务中检查关联，并复用管理员 advisory lock。

## P1-STEP-09 结构事实与目标契约差距

静态证据为 `../backend/src/datainsight/models/workflow.py`。Session、AgentTask、TaskStep 和 TaskEvent 的 task/session/step 关联使用 CHAR(36)；Report 和 TaskEvent 的自身主键为 BIGINT。API 示例不能据此将所有 ID 都写成 UUID；后续 BIGINT 接口表示仍待设计。当前没有完整远端 Task 映射或 attempt 持久化机制，P4-02 负责，不在此设计新表。

AgentTask.idempotency_key 的唯一约束只证明结构约束，不证明请求去重、请求载荷冲突检测、可靠派发或取消已实现。TaskStep.output JSON 可空；Report.content/status 存在，但不能据此认定结果耐久保存流程、版本绑定、报告就绪或对象授权已经交付。

已批准语义：分析任务 completed 必须保证必需步骤成功、结果耐久保存且可授权读取；保存未完成不得提前成功，重试耗尽记录持久化阶段错误。报告独立状态、绑定确定分析结果版本，报告失败不回退分析成功。平台服务负责存储事务，Agent 不直连平台库。状态、事件与输出的一致性、结果上限、保留/过期及失败/部分输出归 P2-02；读取归 P2-03A；分析 schema 归 P5-03；报告归 P5-04。精确字段、枚举、状态机及必要增量迁移尚待相应设计，本文不新增结构。

UTC 是现有存储约定，不代表本次验证了数据库连接/session 时区。DATETIME(6) 与 CURRENT_TIMESTAMP(6) 的实际运行保障归 STEP-11 运行基线核对；业务时区与展示转换分别归 P3-02/P7-02。迁移 upgrade/downgrade/upgrade 和实际约束复核仅归 STEP-10 的独立测试库。本阶段没有执行本文所列迁移命令，也未修改模型或数据库。
