# 多 Agent 经营分析能力说明

本文描述当前已实现的真实多 Agent 经营分析链路。所有结论来自真实查询：模型负责理解、规划与解释，SQL 与后端负责数据计算。

## 1. 组成

| 组件 | 位置 | 职责 |
| --- | --- | --- |
| 平台 API | `backend/src/datainsight/main.py` | 登录、会话、任务、报告、Agent 目录（`GET /api/v1/agents`） |
| 编排层 | `orchestration/{registry,planner,dispatch,pipeline}.py` | Agent Card 发现、模型规划、并行调度、结果聚合、报告合成 |
| 销售分析 Agent | `AGENT_PROFILE=sales`，端口 8766 | 销售总额、品类/渠道结构、月度趋势 |
| 产品分析 Agent | `AGENT_PROFILE=product`，端口 8767 | 产品/SKU 排行、集中度、品牌 |
| 退款分析 Agent | `AGENT_PROFILE=refund`，端口 8768 | 退款金额、退款原因分布 |
| MCP 服务 | `integrations/mcp/server.py`，端口 8765 | 只读 SQL 安全层、表结构发现 |

三个 Agent 是三个独立进程、独立 Agent Card、独立 A2A 端点，各自持有自己的模型会话与 MCP 工具调用，不是同一 Agent 的别名。

## 2. 一次分析的执行顺序

1. **发现**：编排层并发拉取已配置端点的 Agent Card（`/.well-known/agent-card.json`），只接受回环 HTTP 地址；不可达的 Agent 直接缺席，不伪造能力。
2. **规划**：把发现的 Agent 能力目录交给模型，输出 `{"tasks":[{"agent","question","reason"}]}`（1–3 个）。模型不可用或输出非法时退化为关键词路由，并记录 `RULE_PLANNER`。
3. **并行调度**：`asyncio.gather` 并发向每个被选中的 Agent 发送 A2A `SendMessageRequest`，各自独立执行模型工具循环。
4. **聚合**：合并数据集（上限 6）、图表（仅保留 ≥2 个数据点的维度）、事实、推断与限制；失败 Agent 以错误码显式列出。
5. **指标计算**：所有指标在 Python 中由返回行计算（`agents/metrics.py`），不依赖模型心算。
6. **报告合成**：模型只基于“各 Agent 结论 + 已算好的指标”撰写最终摘要；失败时使用确定性拼接摘要，并标注模式。

## 3. 指标口径

| 指标 | 计算 | 说明 |
| --- | --- | --- |
| 销售总额 `paid_sales` | `SUM(orders.total_amount)`，状态 `paid/completed` | 由销售 Agent 的单行汇总查询提供 |
| 有效订单数 `order_count` | 同口径订单计数 | — |
| 客单价 | 销售总额 / 有效订单数 | — |
| 退款金额 `refund_amount` | `SUM(refunds.amount)`，状态 `approved` | 由退款 Agent 提供 |
| 退款金额率 `refund_amount_rate` | 退款金额 / 销售总额 | 金额口径，**不等同于退款订单率**；只在两者时间范围与币种一致时计算 |
| 首位产品集中度 | 首位产品销售额 / 榜单合计 | 由产品 Agent 的排行行计算 |

退款 Agent 被明确要求不自行给比率，避免同一报告出现两个分母不同的退款率。

## 4. 运行模式

| 模式 | 含义 |
| --- | --- |
| `MULTI_AGENT_LLM_MODE` | 模型规划 + 各 Agent 均走模型 + 模型汇总 |
| `MULTI_AGENT_MIXED_MODE` | 部分环节规则降级（规划或汇总或个别 Agent） |
| `MULTI_AGENT_RULE_MODE` | 全部 Agent 规则降级 |
| `RULE_FALLBACK_MODE` | 单 Agent 旧链路降级（保留兼容） |

前端徽标与 `provenance.mode` 一一对应，不做美化。

## 5. 安全边界

- 业务数据只经 MCP：单条 SELECT、表白名单 `orders/order_items/products/refunds`、禁止子查询/CTE/UNION/变量、函数白名单、强制 `LIMIT 200`、只读会话、3 秒执行上限、审计日志。
- 模型不能绕过 MCP：工具参数只允许 `{"sql": ...}`，其他工具名一律拒绝。
- 传输地址仅允许回环 HTTP；Agent Card 中声明的接口地址同样校验。
- 失败不伪装：数据失败、超时、预算耗尽都返回明确错误码，不降级成“成功报告”。

## 6. 工具预算与超时

单个 Agent 最多 6 次查询。预算用尽时先关闭工具通道并强制模型基于已有数据给出报告；若一条数据都没有，则诚实失败（`TOOL_BUDGET_EXCEEDED`）。

| 环节 | 上限 |
| --- | --- |
| 单次模型调用 | 45 秒（`LLM_TIMEOUT`，校验上限 90 秒） |
| Agent 分析预算 | 140 秒；A2A 执行上限 150 秒 |
| 并行调度等待 | 145 秒 |
| 规划 | 两次尝试 30 / 20 秒 |
| 汇总 | 45 秒，且不超过总预算剩余 |
| 单次分析总预算 | 250 秒（API 任务超时 260 秒，前端等待 300 秒，Vite 代理 300 秒） |

临时模型错误（超时/服务错误/连接失败/限流）在分析开始 20 秒内重试一次；超过窗口直接进入降级，避免用一次失败的重试吃掉剩余预算。

模型 SDK 自身的重试已关闭（`max_retries=0`）：它会让单次 45 秒超时实际阻塞 90 秒以上，直接击穿 Agent 与总预算的账。重试只由我们的代码发起，且有窗口限制。

并行调度有整体墙钟上限：超时后立即取消未完成的 Agent，用已完成的结果继续出报告，未完成的记为 `AGENT_TIMEOUT`，不会因为一个慢 Agent 让整个请求悬停。

### 6.1 整链二次调度

首轮调度后，凡状态为 `failed` 或结果为 `RULE_FALLBACK_MODE` 的 Agent，在总预算仍剩余 45 秒以上时会自动发起一次重试（并行、独立超时，最多一次）：

- 重试结果优于原结果才替换（模型结果 > 规则结果 > 失败），替换后 `agent_traces[].attempts = 2`。
- 预算不足则跳过重试，直接以首轮结果出报告，并在模式中如实标注降级。
- `provenance.orchestrator.retried_agents` 记录重试后真正改善的 Agent。

`LLM_TIMEOUT` 上限已从 30 秒放宽到 90 秒（默认仍为 30 秒），便于在慢速模型服务上按需调整。

### 6.2 结果配额

单个 Agent 最多贡献 2 张数据集、3 张图表；未被占用的余量再按原顺序补足（数据集总上限 6、图表总上限 8）。这样表达欲强的 Agent 不会把其他 Agent 的数据挤出报告，保证三方可视化都能出现。

多个 Agent 报告同一句话时（忽略空白与大小写差异），事实与推断各只保留一条，并标注最先给出该结论的 Agent，避免同一数字在报告里重复出现。

### 6.2.1 规划用模型

`PLANNER_MODEL` 可指定只用于规划阶段的模型（留空则复用 `OPENAI_MODEL`）。规划每次请求只调用一次模型，换更快的模型能直接缩短最慢环节，且不影响各专业 Agent 的结论质量。实际使用的模型写入 `provenance.orchestrator.planner_model`。

### 6.3 模型时延基线（2026-11-06 实测）

规划型探测：连续 8 次 p50 7.67 s、最大 12.5 s、0 超时；3 并发 9 次 p50 7.75 s、最大 11.36 s、0 超时（`demo/logs/model-latency-*.json`）。

真实分析链路（含工具调用的 90 次模型请求）：p50 **5.82 s**、p95 **19.06 s**、最大 52.2 s，`status=unavailable` 0 次。结论：正常时延远低于 30 秒，历史 `MODEL_TIMEOUT` 属于服务商瞬时抖动；演示环境把 `LLM_TIMEOUT` 设为 45 秒（校验上限 90 秒）以覆盖长尾，并配合二次调度兜底。

## 7. 已知边界

- 经营数据为合成演示数据，覆盖约 182 天（2026-05 至 2026-11）。
- 模型身份由服务商声明，未独立验证。
- 编排层与 Agent 同机部署，未实现跨主机注册中心。


## 8. 日期口径

报告的时间范围不再由模型叙述决定：编排层优先读取查询返回的 `period_start/period_end` 列，其次取 `day/month/ordered_at/refunded_at` 的最小与最大值；两者都没有时才拼接各 Agent 自述，并标注「以实际查询筛选为准」。摘要只允许原样引用该范围，不允许自行推断起止日期。

## 9. 多轮追问

同一会话内的后续提问会承接上一份报告，而不是从零开始。

执行顺序：

1. 提交问题前，`recent_reports` 取本会话最近 2 份已完成报告（仅本会话、仅本人）。
2. `history_context` 把每份报告压成 `{question, summary, metrics, data_range}`，单条摘要 ≤400 字、整体 ≤2000 字，超出时丢弃更早的一轮。
3. 规划阶段把这段回顾写进系统提示，要求模型在问题依赖上文时自行补全语义；独立问题忽略上文。
4. 上下文还包含上一轮的**表格形状**：最近 2 张表的标题、列名、行数与 2 行示例（数值保留两位小数、长文本截断），追问「把刚才那个表按渠道拆开」时，模型沿用同样的指标口径、只换维度。
5. 规则降级路径用「上一轮问题 + 当前问题」共同做关键词路由；若当前问题含「那 / 呢 / 其中 / 它 / 继续」等指代标记且 ≤30 字，会改写成「承接上文「上一问」；追问：当前问」，让专业 Agent 拿到自洽的任务。
6. 报告 `provenance.followup = {used_history, reports}`，前端据此显示「承接上文 N 轮」徽标。

边界：

- 只读取本会话、本人、已完成且有报告的历史；失败任务不进入上下文。
- 上下文有上限：每轮最多 2 张表、2 行示例，整体 ≤3000 字，超出丢弃更早一轮。
- 只传表格形状与示例值，不传完整明细；新的数字仍必须由本次查询产生。
- 追问不会改写历史报告；每轮都是新的任务与新的报告。


## 10. 指标口径校验

每个指标都带 `period`（查询实际覆盖的日期区间）、`filters`（状态过滤）、`unit`、`evidence_id`（来源查询）。

跨 Agent 比率在 `agents/metrics.py::combine` 中计算前先校验：

| 情况 | 处理 |
| --- | --- |
| 任一侧缺少可核实的时间范围 | 不计算，记录 `PERIOD_UNKNOWN` |
| 两侧时间范围不同 | 不计算，记录 `PERIOD_MISMATCH` 并写明双方区间 |
| 两侧币种不同 | 不计算，记录 `UNIT_MISMATCH` |
| 全部一致 | 计算，`filters` 写明分子分母的 `evidence_id` |

未通过的校验会写进 `metric_issues`，同时作为限制项出现在报告里；界面用独立区块展示，并说明「这些指标未被计算，而不是被算成 0」。

## 11. 事实、推断与建议

| 分类 | 来源 | 约束 |
| --- | --- | --- |
| 事实 `facts` | 各 Agent 的查询结论 | 每条都带 `【Agent｜证据 evidence_id】` 前缀，证据可在 `evidence` 索引中查到列、行数、区间 |
| 推断 `hypotheses` | 各 Agent 的可能解释 | 明确标注「尚非已证实原因」 |
| 建议 `recommendations` | 各 Agent 与汇总模型的行动建议 | 由 `classify_statement` 按「建议/应/优先/考虑…」判定，**不会进入事实** |
| 洞察 `findings` | 事实 + 汇总模型的测量性表述 | 汇总文本没有单一证据行，因此只进洞察，不进事实 |

## 12. 失败与重试轨迹

每个 Agent 轨迹包含：`status`、`stage`（discovery / tool_loop / analysis_budget / model / report / completed）、`error_code`、`attempts`、`elapsed_ms`、`model_calls`、`tool_calls`、`rows`、`correlation_id`。Agent 失败时会把脱敏的失败产物（错误码 + 阶段）作为 artifact 回传，编排层据此展示「失败在哪个阶段」，前端与 `provenance` 使用同一份数据。

并行调度有整体墙钟上限：超时立即取消未完成调用，并等待其清理（关闭流、客户端与连接池），再用已完成结果出报告；被取消的 Agent 记为 `AGENT_TIMEOUT`。

## 13. 异步任务架构

| 能力 | 实现 |
| --- | --- |
| 立即返回 | 请求带 `Prefer: respond-async` 时返回 202，正文含 `task_id` 与 `status=running` |
| 后台执行 | `services/task_runner.py` 在进程内以 asyncio 任务运行，独立数据库会话 |
| 状态与进度 | `GET /api/v1/tasks/{task_id}` 返回 `status` 与 `progress{stage, step_count, finished_steps, updated_at}` |
| 前端 | 提交后轮询（1.5s），页面刷新后可在会话中看到进行中/已完成结果 |
| 心跳 | 每 15 秒更新任务 `updated_at` |
| 异常回收 | 启动时把 `updated_at` 超过 10 分钟仍在 running 的任务标记为 `TASK_STALE` |
| 取消 | `POST /api/v1/tasks/{task_id}/cancel`，取消后任务以 `ANALYSIS_INTERRUPTED` 结束 |
| 幂等 | 同一 `X-Idempotency-Key` 重放返回原任务，不重复执行 |

未实现 SSE：进度通过轮询提供（需求允许轮询或 SSE 二选一）。多进程部署时需要把 `task_runner` 换成外部队列，当前实现仅覆盖单进程。

## 14. 固定评测集

`demo/eval-suite.py` 覆盖 6 个确定性场景，全部与真实 HTTP 和真实数据库比对，不由模型打分：

| 用例 | 断言 |
| --- | --- |
| routing | 产品问题必须选中 product Agent，模式为 `MULTI_AGENT_*` |
| metrics | 报告里的销售总额与直接 SQL 求和相差 < 1 元 |
| refund_scope | 有退款率时两侧 period 必须相同；无退款率时必须有对应 `metric_issues` |
| followup | 追问 `used_history=true` 且命中退款 Agent |
| evidence | 每条事实都能在 evidence 索引中找到对应 `evidence_id` |
| cancel | 提交后取消，任务在 2 秒内进入终态 |
