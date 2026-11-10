# 多 Agent 经营分析验收记录

日期：2026-11-05（2026-11-06 追加降级率优化复验）
范围：在既有“真实模型 + A2A + MCP + MySQL”闭环基线上，补齐产品维度数据、多 Agent 并行协作、确定性指标计算、前端展示与历史恢复。
证据：`demo/logs/` 下带时间戳的 JSON 与 PNG，均为真实 HTTP / 真实浏览器执行结果，未使用 Mock。

## 1. 实际结果

| 验证 | 结果 | 证据 |
| --- | --- | --- |
| 真实 HTTP 全链路（模型规划 + 3 Agent 并行 + 汇总） | **连续 7 次 PASS，全部 `MULTI_AGENT_LLM_MODE`**（2026-11-06 优化后） | `multi-agent-20261106T012238884694Z`、`012359120252Z`、`012535807478Z`、`012653128727Z`、`012808507983Z`、`012958680411Z`、`013100267112Z` |
| API 重启后会话与报告恢复 | PASS（会话 `a3527642…`，指标、Agent 轨迹、数据集均恢复） | `multi-agent-20261106T013421752961Z.json` |
| 真实 Edge 浏览器 | PASS（3 Agent 在线、3 张 Agent 卡、7 张指标卡、48 行数据、4 张图表、`MULTI_AGENT_LLM_MODE`、刷新恢复、页面脚本错误 0） | `multi-agent-browser-2026-11-06T01-32-32-831Z.json` |
| 后端单元/接口测试 | 157 passed | `pytest tests/unit -q` |
| 后端集成测试 | 33 项按项目既有配置默认跳过（需独立集成环境），未在本轮启用 | `pytest tests -q` 输出 `33 deselected` |
| 前端测试 | 21 passed（原 12 项保留 + 新增 9 项） | `npx vitest run` |
| 前端类型检查与构建 | 通过 | `vue-tsc --noEmit`、`vite build` |
| Ruff | `All checks passed!` | `ruff check src tests --no-cache` |

一次真实请求的实际数据（`multi-agent-20261105T072151026479Z.json`，会话 `1194382e…`）：

- 3 个 Agent 全部 `LLM_MODE` 完成：销售 3 次 MCP 查询 12 行、产品 4 次 49 行、退款 1 次 1 行。
- 确定性指标：销售总额 2,090,921.69 元、有效订单 4,512 笔、客单价 463.41 元、首位产品销售额 212,069.05 元、首位集中度 10.14%、退款金额 109,762.39 元、退款金额率 5.25%。
- 数据集 6 张、图表 4 张、事实/推断/限制齐全，`provenance.orchestrator.planner = LLM_PLANNER`、`synthesis = LLM`。

## 2. 完成内容

1. **数据质量与产品维度**：新增 `products`、`order_items`，订单增加 `channel`、退款增加 `reason`；生成 182 天、4,967 笔订单、6,677 条明细、24 个 SKU、317 笔退款的合成经营数据，订单金额与明细行一致。
2. **MCP 安全层**：表白名单扩展到 `products/order_items`，新增 `describe_business_schema` 工具；仍为单条 SELECT、禁子查询/CTE/UNION/变量、函数白名单、强制 `LIMIT 200`、只读会话、3 秒上限。
3. **多 Agent**：销售 / 产品 / 退款三个独立 A2A 服务，各自 Agent Card、独立模型会话与 MCP 调用；编排层并发发现 Agent Card、模型规划、并行调度、结果聚合。
4. **指标计算**：`agents/metrics.py` 用查询返回行计算销售总额、订单数、客单价、首位产品销售额与集中度、退款金额、退款金额率（金额口径），模型不参与算术。
5. **报告合成**：模型基于各 Agent 结论与已算指标撰写最终摘要；失败时使用确定性拼接并标注模式。
6. **前端**：指标卡、协作 Agent 卡片（模式/查询次数/行数/耗时/失败码）、Agent 在线状态、图表（日期序列自动折线），报告与历史恢复完整保留。
7. **鲁棒性**：模型输出容忍代码块/包裹文本/嵌套 `report`；预算耗尽时关闭工具通道强制基于已有数据回答；已有数据时模型失败保留查询结果而非丢弃；临时模型错误在预算窗口内重试一次；规划与汇总超时各自受限并按剩余预算自适应；首轮降级/失败的 Agent 会有一次整链二次调度（模型结果优于规则结果才替换）。

## 2.1 降级率优化（2026-11-06 追加）

改动：`LLM_TIMEOUT` 上限 30 → 90 秒（默认值不变）；`dispatch` 支持按剩余预算传入超时；新增 `_retry_degraded_agents` 二次调度；`provenance.orchestrator.retried_agents` 与 `agent_traces[].attempts` 记录重试事实。

测试：新增 4 项单元测试（等级判定、重试替换、预算不足跳过、劣质重试不回退），后端单测 138 passed、Ruff 通过。

### 2.1.1 复验结果（Docker 启动后）

真实环境复跑 7 次，全部 `MULTI_AGENT_LLM_MODE`，0 次降级：

- 90 次真实模型调用：p50 **5.82 s**、p95 **19.06 s**、最大 52.2 s（单个长尾），`status=unavailable` **0 次**，`agent_fallback` **1 次**（被二次调度修复，见下）。
- **二次调度生效实证**：`multi-agent-20261106T012359120252Z.json` 中产品 Agent 首轮降级，二次调度拿到 `LLM_MODE` 后替换，`retried_agents=["product"]`、`retry_details[0].improved=true`，最终模式为 `MULTI_AGENT_LLM_MODE`。没有该机制时这次请求会是 `MIXED`。
- 演示运行配置 `demo/.runtime.json` 的 `model_timeout` 由 30 秒调整为 **45 秒**（依据：正常时延 p95 ≈ 19 s，30 秒阈值与长尾碰撞；`LLM_TIMEOUT` 校验上限已放宽到 90 秒）。该值可随时改回。
- 期间 09:08–09:12 出现过一次服务商侧故障窗口（`MODEL_CONNECTION_FAILED` 连续出现），该窗口内请求按设计降级并如实标注（`multi-agent-20261106T010839521369Z` 为 `MULTI_AGENT_RULE_MODE`，`011207391937Z` 任务失败），未伪装成功。

### 2.1.2 其他同日优化

- **结果配额**：每个 Agent 最多 2 张数据集 / 3 张图表，余量再补足（总上限 6 / 8），避免单个 Agent 挤掉其他 Agent 的数据。
- **事实去重**：多个 Agent 给出同一结论时（忽略空白/大小写）只保留一条并标注首个来源。
- **可观测性**：模型调用记录 `elapsed_ms`、`payload_chars`、`tool_calls`；A2A Agent 进程启用统一日志格式（此前 INFO 被丢弃，导致排障缺时间戳）。
- **前端**：协作 Agent 卡显示“重试 N 次”。
- 测试：后端 138 passed、前端 18 passed、Ruff 通过、前端构建通过。


## 3. 多轮追问（2026-11-06 新增）

能力：同一会话的后续提问承接上一份报告，不重新从零理解。

| 验证 | 结果 | 证据 |
| --- | --- | --- |
| 真实 HTTP 两轮对话 | PASS：首轮 `MULTI_AGENT_LLM_MODE`（仅产品 Agent），追问「那退款呢」自动路由到 refund+sales，`followup.used_history=true, reports=1` | `followup-20261106T025259384621Z.json` |
| 真实 Edge 两轮对话 | PASS：第二份报告显示「承接上文 1 轮」徽标、会话内 2 份报告、刷新后恢复、脚本错误 0 | `multi-agent-browser-2026-11-06T02-35-52-583Z.json` |
| 回归：标准三 Agent 流程 | PASS，`MULTI_AGENT_LLM_MODE`，3 Agent 全 LLM | `multi-agent-20261106T025041639230Z.json`、浏览器 `02-51-40-248Z` |
| 后端单元测试 | 148 passed（含历史摘要、指代改写、追问路由、表格形状、规划模型、日期口径） | `pytest tests/unit -q` |
| 前端测试 | 19 passed（新增「承接上文」徽标契约） | `npx vitest run` |

实现要点：

- `recent_reports` 只取本会话、已完成、最近 2 份；`history_context` 压成问题+结论+指标+数据范围，总量 ≤2000 字。
- 规划提示包含回顾并要求「依赖上文的指代要补全为自洽任务」；规则路径用上一轮问题参与路由，短指代问题改写为「承接上文「…」；追问：…」。
- `provenance.followup` 记录是否使用历史与轮次，前端显示徽标；失败任务不进入上下文。

期间观察：模型服务在 10:20–10:45 再次出现 p50 约 32 s 的慢窗口，导致若干次请求降级甚至失败（如 `multi-agent-20261106T024248130975Z` 为 MIXED）。据此把调用超时定为 45 s、Agent 预算 140 s、调度 145 s、总预算 250 s，前端等待 300 s，并在 10:47 之后取得上述全 LLM 证据。


## 4. 追问复用表格 + 规划模型 + 集成测试（2026-11-06 第三轮）

### 4.1 追问复用上一轮的表格

追问上下文新增「表格形状」（最近 2 张表的标题、列名、行数、2 行示例），使「把刚才那个表按渠道拆开」这类问题可被理解。

| 验证 | 结果 | 证据 |
| --- | --- | --- |
| 真实 HTTP 两轮 | PASS：首轮产品排行，追问后返回 `channel / paid_sales / order_count`，摘要逐渠道给出天猫 737,855.26、官网 682,925.81、抖音 433,969.68、线下 250,503.51 | `followup-reuse-20261106T031408169011Z.json` |
| 历史轮次 | `followup.used_history=true, reports=1`，模式 `MULTI_AGENT_LLM_MODE` | 同上 |

同时修复了一个准确性问题：此前摘要会自行编造时间范围（曾出现「2026-05-01 至 2026-11-30」，真实数据为 05-08 至 11-05）。现在时间范围由查询结果推导（`period_start/period_end` 优先，其次日期列最小/最大），摘要只能原样引用。

### 4.2 规划阶段可用更快的模型

- 新增 `PLANNER_MODEL` 配置（留空复用主模型），规划单独走该模型；实际模型写入 `provenance.orchestrator.planner_model`。
- 单元测试覆盖：网关接受模型覆盖、规划传入配置模型、未配置时保持主模型。

### 4.3 本轮发现并修复的两个超时缺陷

- **Vite 代理 180 秒截断**：真实浏览器里超过 180 秒的分析会表现为「一直转圈」，而同样的请求用 HTTP 客户端却能成功——代理超时短于后端预算（260 秒）。已把 `vite.config.ts` 代理超时调到 300 秒。修复后浏览器两轮验证均通过（`multi-agent-browser-2026-11-06T04-20-35-504Z.json`、`04-23-13-853Z.json`）。
- **模型 SDK 内部重试放大超时**：`max_retries=1` 让一次 45 秒超时实际阻塞 90 秒以上，Agent 预算被吃穿且日志显示单次调用耗时 113 秒。已改为 `max_retries=0`，重试只由编排层在 20 秒窗口内发起。

### 4.4 集成测试

- 新增 `demo/integration-verify.py`：在隔离 demo MySQL 中创建 `datainsight_it_platform`，Alembic 迁移到 head、执行平台 seed，再运行非破坏性集成测试。
- 结果：**25 passed, 8 deselected**（`integration-20261106T0304*.json`）。
- 8 项仍跳过并说明原因：Redis 用例需共用 Redis（不在授权范围）；迁移往返用例需负责人授权的可丢弃 MySQL 清单，未绕过该安全门。


## 5. 收尾项：会话列表与审计可见（2026-11-06 第四轮）

### 5.1 会话列表

- 标题规范化：压缩空白、去掉「帮我/请/麻烦/我想」等前缀、超过 28 字加省略号；保留原问句标点。
- 列表新增 `report_count` 与 `last_active_at`，按最近活动倒序，刚追问过的会话会回到顶部。
- 整页从「每个会话一条查询」改为 3 条聚合查询。

| 验证 | 结果 | 证据 |
| --- | --- | --- |
| 真实 HTTP | PASS：新会话排在首位、`report_count=1`、`last_active_at` 存在、标题长度 ≤29 | `finishing-20261106T062538400138Z.json` |
| 真实浏览器 | PASS：列表显示报告数徽标，刷新后仍按活动时间排序（同一次 `--audit` 运行） | `multi-agent-browser-2026-11-06T06-28-41-666Z.json` |
| 后端单测 | 新增 1 项标题规范化用例 | `pytest tests/unit -q` |

### 5.2 审计可见

- 分析生命周期写入 `audit_logs`：`analysis.submit`（session、问题字数、correlation）、`analysis.complete`（模式、Agent 数）、`analysis.failed`（错误码），与分析任务同事务提交。
- 新增 `GET /api/v1/audit-logs`（`audit:read`），只返回本人记录；前端「操作记录」面板按时间倒序展示动作、模式/Agent 数、任务标识。
- 无权限账号返回 403，界面提示「当前账号没有审计查看权限」，不显示空列表冒充。

| 验证 | 结果 | 证据 |
| --- | --- | --- |
| 真实 HTTP | PASS：提交后能读到 `analysis.submit` 与 `analysis.complete`，`metadata.mode` 为 `MULTI_AGENT_*` | `finishing-20261106T062538400138Z.json` |
| 真实浏览器 | PASS：面板打开后 4 条记录，首条显示「分析完成 多Agent … · N 个 Agent task #…」，可正常关闭 | `multi-agent-browser-2026-11-06T06-28-41-666Z.json` |
| 集成测试 | 新增 1 项：只返回本人记录、元数据保留、他人记录被排除（事务内回滚） | `integration-20261106T0624*.json`（26 passed） |
| 前端单测 | 新增 2 项：动作中文映射与元数据摘要、时间格式化容错 | `npx vitest run`（21 passed） |

该次浏览器运行时模型服务出现短暂 `MODEL_CONNECTION_FAILED`，三个 Agent 降级为规则查询，界面如实显示 `MULTI_AGENT_RULE_MODE`；审计面板与列表功能本身不受影响。


## 6. 准确性与长任务优化（2026-11-06 第五轮）

### 6.1 指标口径校验

- 每个指标新增 `period`（查询实际覆盖区间）、`filters`、`unit`、`evidence_id`。
- 跨 Agent 退款率在计算前校验时间范围与币种：不一致则**不计算**，写入 `metric_issues`（`PERIOD_UNKNOWN` / `PERIOD_MISMATCH` / `UNIT_MISMATCH`），并作为限制项展示。
- 为让口径可校验，三个 Agent 的汇总查询被要求同时返回 `period_start/period_end`。

实测：`async-20261106T070142761270Z.json` 中因销售总额缺区间触发 `PERIOD_UNKNOWN`，退款率未被计算——这是按设计拒绝，而不是算出一个错误数字。

### 6.2 事实 / 推断 / 建议分离

- 事实只来自 Agent 查询，每条带 `【Agent｜证据 id】`；`evidence` 索引给出列、行数、区间。
- 汇总模型的测量性表述进入 `findings`，行动表述由 `classify_statement` 判定进入 `recommendations`，不进入事实。
- 前端新增「建议」区块与「证据索引」，并标注「建议不是查询结果」。

### 6.3 失败与重试轨迹

- Agent 轨迹补齐 `stage`（discovery/tool_loop/analysis_budget/model/report）、`attempts`、`correlation_id`；失败时通过脱敏 artifact 回传错误码与阶段，前端显示「错误码 · 阶段」。

### 6.4 并行任务清理

- 调度超时后取消未完成调用，并等待其 `finally` 完成（关闭响应流、A2A 客户端与 httpx 连接），再用已完成结果出报告。

### 6.5 执行状态与模式分离

- 新增 `execution_status`（completed/partial/failed），与 `provenance.mode` 并列展示；规则降级的 Agent 仍计为「已执行」。

### 6.6 产品排行口径

- 同时给出 `top_product_share`（榜单内占比，定义为「首位 / 榜单合计」）与 `top_product_share_of_total`（首位 / 同期全量销售），并在定义里写明区别。

### 6.7 异步任务

- `Prefer: respond-async` → 202 + `task_id`，实测 1.38 秒返回；后台执行。
- `GET /tasks/{id}` 提供 `progress{stage,...}`；前端 1.5 秒轮询，刷新后仍能取到结果。
- `POST /tasks/{id}/cancel`：实测取消后任务以 `ANALYSIS_INTERRUPTED` 终态结束。
- 启动时回收 `TASK_STALE`；心跳每 15 秒更新 `updated_at`；幂等键重放返回原任务。

### 6.8 固定评测集

`demo/eval-suite.py`：**6/6 通过**（路由、指标对账、退款口径、追问上下文、证据完整、取消终态），证据 `eval-20261106T070332102763Z.json`。

### 6.9 本轮测试汇总

| 项 | 结果 |
| --- | --- |
| 后端单元/接口 | 157 passed |
| 集成（隔离库） | 26 passed（8 deselect：Redis 与迁移清单需授权） |
| 前端 | 21 passed，typecheck + build 通过 |
| Ruff | 通过 |
| 真实 HTTP 异步全链路 | PASS（`async-20261106T070142761270Z.json`） |
| 真实浏览器 | PASS（`multi-agent-browser-2026-11-06T07-10-03-965Z.json`，LLM 模式） |
| 评测集 | 6/6 PASS |

### 6.10 遗留

- SSE 未实现，进度以轮询提供（需求允许二选一）。
- `task_runner` 是单进程内存实现；多副本部署需替换为外部队列，且取消只对执行进程有效。
- 心跳与回收依赖 `updated_at`，进程被强杀后最长 10 分钟才回收。
- 退款率在缺少区间时按设计拒绝，因此部分提问不会给出该指标。
