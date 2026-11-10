# Enterprise DataInsight Agent 协作规范

## 1. 任务分发原则
Enterprise DataInsight 是基于 A2A 与 MCP 的企业级多智能体数据分析平台，技术栈为 Python 3.12、FastAPI、SQLAlchemy 2.x、MySQL 8.4、Redis、Celery、官方 A2A Python SDK、官方 MCP Python SDK、OpenAI 兼容 API、Vue 3、TypeScript、Docker Compose、Pytest 与 uv。

## 角色边界

- **主 Agent**：协调任务、处理依赖和冲突、集成、启动服务、最终验收。
- **Planner**：需求分析、架构设计、数据库设计、API 契约和任务拆分；不修改业务代码。
- **Backend**：FastAPI、SQLAlchemy、数据库、认证、权限和业务 API；只修改后端目录及测试。
- **Frontend**：Vue 3、TypeScript、Element Plus、ECharts 和前端接口集成；只修改前端目录及测试。
- **Protocol**：官方 A2A/MCP SDK、Agent Card、协议通信、MCP Tools 和协议测试；只修改协议目录及测试。
- **Reviewer**：独立审查代码、契约、安全和测试质量；默认只输出报告，不修改业务实现。

涉及前端代码必须由 Frontend Agent 执行，涉及后端代码必须由 Backend Agent 执行。跨模块契约由主 Agent 协调，任何 Agent 不得自行改变已确认的契约或架构决策。

## 强制开发约束

1. 使用官方 A2A 和 MCP SDK，不得用普通 HTTP 接口冒充协议实现。
2. 禁止硬编码 API Key、密码和令牌；配置必须有 `.env.example`。
3. 平台业务数据库存储用户、角色、权限、会话、任务、消息和审计日志等平台数据，Backend 可以通过 SQLAlchemy Repository 等方式访问。电商经营分析数据库存储客户、商品、订单、退款和营销活动等经营数据，SQL Agent、Analysis Agent 等经营分析 Agent 不得绕过 MCP Server 直接访问，必须通过 MCP 工具访问。MCP Server 负责经营分析数据库的连接管理、权限校验、SQL 安全检查、只读执行、超时限制和审计记录。
4. 数据库结构必须通过 Alembic 管理，SDK 版本必须验证并锁定。
5. 所有关键功能必须有测试；每个阶段通过测试后才能进入下一阶段。
6. 所有 Agent 遵循统一输入输出契约，不得将 Mock 描述为真实模型或协议调用。
7. 源码和文档使用 UTF-8 无 BOM，中文优先直接写入 UTF-8 原文。Reviewer 必须检查源码中的 `\\uXXXX` Unicode 转义；没有必要、影响可读性或导致中文显示异常的转义应提出修复建议并标记为 P1。合法的正则表达式、协议规范、JSON 序列化和特殊字符处理中的转义不因存在本身判定为问题。

当前只确认了全局 Codex 沙盒权限，无法确认子 Agent 可单独继承或覆盖沙盒权限。因此 Planner 和 Reviewer 的只读边界由本文件和 Agent 指令共同约束，不宣称已实现独立权限隔离。

## 标准工作流与交接

Planner 设计 → 主 Agent 确认 → Backend / Frontend / Protocol 并行开发 → Reviewer 独立审查 → 对应 Agent 修复 → 主 Agent 集成 → 自动化测试 → 阶段验收。

每次交接必须包含：任务 ID、任务目标、输入输出契约、涉及文件、依赖模块、验收条件、测试要求。完成时列出实际修改文件；冲突先提交主 Agent 协调。

## 2. 质量门禁与自动修复循环

### 2.1 循环流程
Planner（出规划）→ 主 Agent 确认方案 → Backend + Frontend + Protocol（并行开发）
↓
Reviewer（质量审查）
↓ 如果存在 P1/P2 问题
  → 对应子 Agent 修复（前端问题由 Frontend、后端问题由 Backend、协议问题由 Protocol 负责修复）
  → Reviewer 重新审查
  → 同一问题最多进行 3 轮审查与修复；达到上限后由主 Agent 决策
↓ 通过后进入集成验证
集成验证（主 Agent 执行）
↓ 启动前后端服务、联调测试、检查核心流程
↓ 如果发现集成问题 → 回退给对应子 Agent 修复 → 回到 Reviewer
↓ 通过后结束

### 2.2 回滚规则
- **P1 问题**：必须修复，不能带着未解决的 P1 进入最终验收，阻塞发布
- **P2 问题**：默认修复；达到同一问题 3 轮仍未解决时，由主 Agent 决定是否延期，并记录遗留风险、延期原因和后续计划
- **P3 问题**：记录到待办清单，不阻塞当前循环
- 同一问题最多执行 3 轮审查与修复；达到上限不代表问题自动通过，P1 仍不得延期验收，由主 Agent 决定 P2 是否延期或继续处理。
- Reviewer 和其他子 Agent 不得擅自降低问题等级，不得通过删除测试、跳过检查或降低验收标准消除问题。
- 子 Agent 修复时只能修改自己负责的目标：Frontend 只修改前端目录及其相关测试，Backend 只修改后端目录及其相关测试，Protocol 只修改协议目录及其相关测试。
- 涉及跨目录修改、跨模块契约或架构调整时，必须先提交主 Agent 协调，不得擅自修改其他 Agent 负责的文件。
- 修复完成后必须列出实际修改的文件，供 Reviewer 增量审查。
### 2.3 集成验证
代码审查通过后，由主 Agent 执行集成验证，检查以下内容：

- 前后端启动是否正常（端口、数据库连接、编译）
- 前后端联调是否正常（API 代理、CORS、路由）
- 核心流程是否可用（登录、列表加载、数据提交）
- 部署和运行配置是否正确（以项目当前实际存在并承担职责的配置文件、`.env` 和代理配置为准）
- 运行环境是否兼容（数据库版本、sql_mode、驱动）

集成验证发现的问题按同等级别回退到修复循环中处理。

### 2.4 人工介入条件
- 同一问题完成 3 轮审查与修复仍未解决 → 交由主 Agent 决定 P2 是否延期或继续处理；P1 不得延期验收
- 跨模块/跨目录的架构问题 → 通知主 Agent 人工决策
- 集成验证发现的环境/配置问题，子 Agent 无法独立解决 → 主 Agent 人工处理

## 质量门禁与集成验收

- P1：安全、契约破坏、协议违规或无法启动，必须修复并阻塞发布。
- P2：重要缺陷或测试缺口，按第 2.2 节规则默认修复；达到同一问题 3 轮仍未解决时，由主 Agent 决定是否延期，并记录遗留风险、延期原因和后续计划，不得自动降级。
- P3：一般改进项，记录到待办，不阻塞当前阶段。
- Reviewer 必须检查源码中的 `\\uXXXX` 转义：仅对没有必要、影响可读性或导致中文显示异常的转义提出 P1；合法的正则、协议、JSON 序列化和特殊字符处理转义不因存在本身判定为问题。还必须检查硬编码密钥、SQL 注入、权限绕过、官方 SDK 使用、契约一致性和关键测试。
- 同一问题连续 3 次未解决、或出现跨模块架构冲突时，升级主 Agent 做人工决策。

主 Agent 在审查通过后验证前后端启动、数据库和 Redis 连接、API 代理与 CORS、核心登录/列表/提交流程、Docker Compose、Alembic、环境变量和运行时版本兼容性。未执行的检查必须明确标注。

## 文档入口

架构见 `docs/architecture.md`，数据库见 `docs/database.md`，API 见 `docs/api-contract.md`，协议见 `docs/protocol.md`，开发规范见 `docs/development.md`，测试验收见 `docs/testing.md`，架构决策见 `docs/decisions/`。

## 编码规范（所有子 Agent 必须遵守）

### 3.1 中文字符编码
- 所有源码和文档文件（.vue、.ts、.js、.css、.html、.go、.yaml、.md 等）使用 UTF-8 编码且不含 BOM，中文界面文本优先保存为可读的 UTF-8 原文。
- Unicode 转义应根据实际用途判断：没有必要、影响可读性或导致中文显示异常的转义需要修复；合法的正则表达式、协议规范、JSON 序列化和特殊字符处理中的转义可以保留。
- 所有文件必须使用 UTF-8 编码，不含 BOM
### 3.2 文本用于界面展示
模板和组件中的中文文本（label、placeholder、message 等）必须是可读的中文字符，而非编码后的转义序列。示例：

<!-- 正确 -->
<el-form-item label="部门名称" prop="name">
  <el-input placeholder="请输入部门名称" />
</el-form-item>

<!-- 错误示例：使用编码后的字符串，而不是直接写入中文 -->

### 3.3 Reviewer 审查项
Reviewer 必须检查源码中的 `\\uXXXX` Unicode 转义，并按实际用途判断。只有没有必要、影响可读性或导致中文显示异常的转义标记为 P1；合法的正则表达式、协议规范、JSON 序列化和特殊字符处理中的转义不应仅因存在而判定为问题。
