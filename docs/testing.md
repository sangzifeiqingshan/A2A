# 测试与验收

## 测试分层

从 `backend/` 执行 `uv run pytest` 运行普通测试；`pyproject.toml` 明确配置 `-m 'not integration'`，默认排除需要基础设施的集成测试。执行 `uv run pytest -m integration` 运行真实 MySQL/Redis 集成测试（包括 API 认证与权限测试）。完整验收必须分别执行这两条命令，默认排除集成测试不代表可以省略集成验收。

| 层级 | 范围 | 工具 | 门禁 |
| --- | --- | --- | --- |
| 单元测试 | Service、Repository、协议 schema | Pytest / 前端测试工具 | 必须通过 |
| 集成测试 | API、数据库、Redis、MCP | Pytest、Docker Compose | 必须通过 |
| 端到端测试 | 登录、列表、提交、关键协议流程 | 待确定 | 阶段验收前通过 |

## 验收清单

- [ ] 后端可启动并连接 MySQL、Redis
- [ ] 前端可启动并正确代理 API
- [ ] A2A/MCP 使用官方 SDK，协议测试通过
- [ ] Alembic migration 可升级和回滚
- [ ] 关键权限、错误和审计路径有测试
- [ ] 未执行的检查已如实标注

## P1-STEP-02 初始化验证

从 `backend/` 运行：

```powershell
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv lock --check
```

P1-STEP-02 实际验证：Pytest 4 passed、0 failed、0 skipped；Ruff 检查和格式检查通过；Mypy 通过；uv 锁文件检查通过。测试覆盖应用构建、`/health` 响应、配置默认值与环境变量覆盖。该步骤未启动数据库、Redis、Docker 或外部模型服务。

## P1-STEP-03 基础设施验证

从 `backend/` 执行：

```powershell
uv run pytest
uv run pytest -m integration
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv lock --check
```

默认测试不连接基础设施；`integration` 测试真实连接 MySQL/Redis。当前实际结果：单元测试 7 passed、2 deselected；集成测试 2 passed、7 deselected；Ruff、格式、Mypy、锁文件检查均通过。容器健康、MySQL 空库、连接查询、Redis 临时键操作和重启持久化均已实际验证。

## P1-STEP-04 平台模型与迁移

真实 MySQL 8.4.13 验证：Alembic revision `5e0b915b80a9` 已升级；`alembic current` 指向 head；`alembic check` 无待迁移差异；MySQL schema 中有 14 张平台表，字符集/排序规则为 `utf8mb4` / `utf8mb4_0900_ai_ci`。外键、唯一约束、索引和 `step_dependencies` 直接自依赖 CHECK 已核实。未创建经营分析表。

执行迁移验证：

```powershell
uv run alembic current
uv run alembic check
uv run pytest
uv run pytest -m integration
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv lock --check
```

CHECK 集成测试验证实际拒绝直接自依赖；该约束不负责检测多步循环。状态具体枚举及审计日志不可变策略仍需在相应业务服务实现时定义和测试。

## P1-STEP-05 认证与 RBAC

从 `backend/` 执行：

```powershell
uv run pytest
uv run pytest -m integration
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run alembic check
uv lock --check
```

单元测试覆盖 Argon2id 正确/错误密码、随机盐、无效输入，以及 JWT 往返、过期、错误签名、缺失 Claims、非法和 `none` 算法 Token、弱密钥和生产占位密钥。真实 MySQL 集成测试覆盖登录失败统一响应、`/me` 敏感字段过滤、多个角色权限合并、401/403、参数伪造无效，以及用户禁用/删除后旧 Token 失效。测试使用唯一临时标识并清理测试用户、角色和权限，不删除或重置现有数据。

STEP-05 未修改数据库模型或迁移；其验收时平台库没有初始化用户、角色或权限。

## P1-STEP-06 平台种子初始化

从 `backend/` 执行：

```powershell
uv run alembic upgrade head
uv run python -m datainsight.cli.init_platform status
uv run python -m datainsight.cli.init_platform seed
uv run python -m datainsight.cli.init_platform status
uv run pytest
uv run pytest -m integration
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run alembic check
uv lock --check
```

seed 需要先配置 `INITIAL_ADMIN_USERNAME`、`INITIAL_ADMIN_PASSWORD`。真实 MySQL 集成测试在外层事务中隔离默认种子数据，验证 Argon2id 哈希、重复初始化不重置密码、状态只读、真实登录、`/me` 和管理权限后回滚测试数据，不跳过已初始化数据库。持久化开发库实际验证：两次重复 seed 均 0 创建、37 跳过，管理员密码哈希未变化；登录和 `/me` 均返回 200，管理员角色及管理权限存在。seed 凭据未输出。

最终门禁结果：默认测试 `21 passed, 9 deselected`；真实 MySQL/Redis integration `9 passed, 21 deselected`；Ruff、格式检查、Mypy、`alembic check` 和 `uv lock --check` 均通过。真实库 head 为 `7a4c2f1d9e10`。迁移 downgrade 未在本阶段执行。

## P1-STEP-07 用户管理 API

实际结果：默认测试 `21 passed, 11 deselected`；真实 MySQL/Redis 集成测试 `11 passed, 21 deselected`；Ruff、格式检查、Mypy、`alembic check` 和 `uv lock --check` 均通过。集成覆盖管理员 API、分页、创建/登录、编辑、启停、角色查询/替换、敏感字段、权限和审计；测试使用随机用户清理数据，不清空开发库。本阶段未新增迁移。

## 审查等级

P1 阻塞发布，P2 默认修复，P3 记录待办。P1 清零后才能进入集成验收。

## P1-STEP-08 角色管理 API

最终授权补测：六个角色路由分别通过真实 API 验证 401 和 403，共 12 项；使用真实登录/JWT/RBAC，不替换权限依赖，请求前后核对角色及关联数据不变。最终执行 `uv run pytest` 为 `21 passed, 26 deselected`；`uv run pytest -m integration` 为 `26 passed, 21 deselected`，均无失败或跳过；Ruff lint、format check、Mypy、Alembic check、uv lock check 均通过。

真实 MySQL 集成测试覆盖角色列表/详情/创建/改名/删除、code/name 唯一冲突、分页边界、`role:manage` 的 401/403、内置角色保护、用户关联和权限关联保护、角色用户敏感字段过滤、审计记录及测试数据隔离。角色管理不新增 ORM 字段或迁移；并发删除与用户角色变更共享管理员 advisory lock，相关并发行为应在阶段验收中复核。

## P0 设计验收

- [x] 需求、MVP 和用户流程明确
- [x] Agent 职责、双数据库边界和总体架构明确
- [x] API、A2A Task、MCP Tool 的 ID 与状态契约已对齐
- [x] SQL AST、白名单、只读、超时、限流和审计方案已定义
- [x] 官方 A2A/MCP SDK 在 P1-STEP-01 实验和 P1-STEP-02 正式后端依赖环境中安装/导入验证（A2A 1.3.0、MCP 2.3.0）
- [x] Reviewer 独立审查通过并记录问题（P1=0、P2=0、P3=3）

## P1-STEP-09 文档校准验收范围

本节是 2026-11-03 的文档工作记录，不覆盖或重新解释上述历史验收。P0 的“已对齐”是当时设计验收，不表示当前精确状态枚举、远端 ID 映射、结果版本或完整对象授权已经实现；当前事实与未决项统一见 `architecture.md` 的能力矩阵和契约追踪矩阵。

本工作包只执行静态文件阅读、文档契约对照、独立 Reviewer 审查和本次操作前后的文件范围核验；UTF-8 无 BOM、相对链接目标、历史证据保留也属于文档检查。无可靠 Git 历史，文件比较只证明本次受控操作，不补造历史差异。

本阶段不执行 pytest/integration、Ruff、format、Mypy、Alembic、uv lock、启动联调、真实 SDK 或模型测试；它们不验证本次纯文档改动且部分命令会生成缓存或连接服务。没有连接 MySQL/Redis，没有运行 seed 或迁移，不能将任何历史通过数量写成本次运行结果。

文档验收必须确认：唯一能力矩阵有证据及状态；执行/持久结果/报告语义一致；平台/远端 ID 区分；幂等及版本没有扩大为未实现的全局能力；对象跨用户访问与业务时区保持待决策；差距归属既有工作包；未修改历史结论、路线图、代码、测试、模型、迁移、依赖或环境配置。

ADR 判断见 `architecture.md`：当前仅校准已批准规则，无需新增决策文档。Reviewer 须独立审查事实、契约、安全与责任映射；审查结果以实际报告为准，不预填通过。后续运行时实现仍按变更选择本页的普通、集成及回归门禁，本文的文档检查不能替代它们。STEP-10 负责独立库迁移往返，STEP-11 负责资源生命周期，两者均未由本阶段执行。

### 本阶段独立审查与验收记录

2026-11-03，独立 Reviewer 对八个授权文档及相关静态证据完成实质审查。初审 P1=0、P2=1、P3=0：security.md 的租户限流表述与 MVP 范围有歧义；已明确租户维度仅适用于未来多租户扩展，保留用户/适用 Tool 限流，复审确认修复。最终未解决 P1=0、P2=0、P3=0。

审查覆盖能力事实、状态三分与失败边界、平台/远端 ID、幂等、对象授权、UTC/版本、SDK 证据、后续责任和既有 DAG。主 Agent 静态检查确认八个文档为 UTF-8 无 BOM，文档 Markdown 链接目标无缺失，源码 Unicode 转义检索无命中。本次受控操作的 94 个非环境/缓存文件前后 SHA256 比较仅发现白名单八个文档变化，无新增或删除；路线图、源码、测试、迁移、依赖及配置未变。该范围不包括虚拟环境和缓存，不替代 Git 历史证明。

文档交付验收结论 PASS，不代表运行时或后续里程碑验收。静态发现的 409 错误 code 映射差距已记入 api-contract.md；非白名单 requirements.md 的滞后表述已记入 architecture.md，均未越权修复。未决设计继续由既有后续工作包承接。本阶段未运行测试或质量工具、未连接服务、未执行 STEP-10/11，也未修改路线图上的执行状态。

## P1-STEP-10 FIX-02 迁移验证（2026-11-03）

本节记录本轮实际结果，不修改历史验收。当前整体结论 BLOCKED，不能宣告 STEP-10 PASS。

### 专用迁移入口和安全边界

从 backend 执行，证据目录必须位于项目之外：

```powershell
uv run python -B tests/migration_support.py --execute --evidence-root <外部证据目录> -- D:/A2A/backend/tests/integration/test_migration_roundtrip.py -m integration -v -x
```

普通 `uv run pytest` 排除 integration，不创建 Docker 资源。直接运行迁移用例但未启用专用入口时明确失败，不自动 skip，也不回退开发连接。每例 function fixture 创建独立 MySQL 8.4 容器、tmpfs、随机回环端口、账户、manifest 和报告；迁移前核验完整容器 ID、标签、镜像、挂载、网络及端口，再核验数据库 UUID、版本、数据库名、账户和授权。readiness 使用专用账户 TCP 查询四列并严格解析；Docker JSON 保留 bytes，文本严格 UTF-8。

Alembic 在无项目 .env 的临时工作目录通过独立子进程运行，只接收当前用例配置。初始 revision 以历史 upgrade 在内存中捕获的表与索引为参照，HEAD 与当前 ORM 对照。快照规范化 MySQL 类型精度及默认值；MySQL 自动建立的外键支持索引允许额外存在，但所有声明索引必须匹配。版本表不混入业务表快照，base 另行核验版本表不存在或为空。

成功、断言失败和初始化异常均进入身份核验后的精确清理。只删除 manifest 的完整容器 ID，不清理开发容器、网络或卷。故障注入只作用于专用资源，清理错误必须保留；受控清理故障用例分别记录失败和同 manifest 的最终清理。真实迁移失败后停止该实例后续迁移，保存 revision、结构和错误，不 stamp、不直接重试降级。证据保存在宿主机外部目录。

### 本轮实际结果

- 安全单元测试：44 passed；原有 18 项编码回归保留，新增 readiness 和历史结构参照校验通过。
- 专用迁移：正常顺序 2 passed；逆序 2 passed；两个用例单独各 1 passed；重复组 2 passed；故障清理 5 passed。真实 MySQL 8.4.13 完成 upgrade head / downgrade base / upgrade head、逐 revision、约束正反例、HEAD ORM 对照和结构快照比较；所有迁移命令退出码 0，专用实例 Alembic check 通过。
- 历史角色按 legacy-<id> 回填，code 唯一和非空约束生效；自定义 code 降级删除后再次升级重新生成 legacy 值，不能恢复自定义值，不属于无损数据往返。
- `uv run pytest`：65 passed、33 deselected，退出码 0，无 skip。
- 全量 `uv run pytest -m integration` 在另建的专用 MySQL/Redis 环境中执行；从外部工作目录需显式传 `--project D:/A2A/backend`、`-c D:/A2A/backend/pyproject.toml` 和 `D:/A2A/backend/tests`。首次遗漏测试路径收集 0 项、退出码 5；保留记录后使用全新实例纠正。纠正后 30 passed、1 failed、65 deselected，退出码 1，并因 -x 停止。迁移模块 7 项通过；失败为既有 test_user_management.py:248 硬编码 DELETE /roles/127 预期 409，独立新库返回 404。没有为适配该假设而预置 ID 127 或修改非白名单测试。
- `uv run ruff check .`、`uv run ruff format --check .`（56 文件）、`uv lock --check`：退出码 0。
- `uv run mypy tests/migration_support.py`：退出码 0；要求的全量 `uv run mypy .`：退出码 1，118 errors in 12 files（55 files checked），涉及既有测试缺少类型注解、Settings 参数识别和 Alembic 环境脚本等。局部通过不能替代全量失败，未扩大白名单修复。
- 全量回归另有异步连接终止时的事件循环错误日志；未在本阶段改动资源生命周期，不能将它认定为已解决。
- 共 26 个临时 MySQL run、2 个临时 Redis 实例均有精确清理记录；执行前后容器、卷、网络集合完全一致，无临时实例遗留。

本轮证据根目录：`C:/Users/刘成龙/AppData/Local/Temp/datainsight-finalfix-e177b01181924967a8abe49ccb130396`。每 run 含 manifest、Docker 身份、MySQL 身份、迁移日志、结构快照、清理和结果。全量回归与 Mypy 失败须提交负责人决定，不删除断言、不绕过检查。独立 Reviewer 结论以本轮实际报告为准；未获负责人验收前 STEP-10 保持 BLOCKED，不进入 STEP-11。
