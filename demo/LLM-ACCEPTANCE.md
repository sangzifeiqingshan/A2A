# 模型分析阶段验收

本地真实模型工具调用闭环已验证；阶段整体为 CONDITIONAL PASS，尚非全部任务书能力或生产验收。独立结论见 LLM-REVIEW.md。

## 实际结果

- 后端原23项协议测试完整保留；新增模型、安全、纠错及故障测试21项，workflow4项，共48 passed。模拟provider测试仅证明代码行为，不作为真实模型证据。
- 前端12 tests passed，构建通过。原7项测试保留，新增模式、降级、多数据集和恢复契约验证。
- Ruff check与相关新文件format检查使用--no-cache通过。
- 真实模型基础探测：logs/model-probe-20261105T032607707853Z.json，负责人指定gpt-5.6-terra，指定OpenAI兼容服务地址。底层模型身份由服务商声明，未独立证明。
- 真实复合问题HTTP：logs/llm-verification-20261105T033919703450Z.json，LLM_MODE，5次模型响应、4次MCP查询、报告9；独立Reviewer只读读取持久化结果逐值核对。
- 真实Edge新提问：logs/llm-browser-2026-11-05T03-55-05-569Z.json及PNG，原规定复合问题，LLM_MODE、3次模型响应、10行查询结果、图表、刷新恢复、页面脚本错误0；不是恢复旧会话替代提交。
- API重启后新模型会话恢复：logs/llm-verification-20261105T043928455142Z.json，session 8a3eea12-586e-4a8b-a183-aaa82545341e，通过。
- 真实降级界面：logs/llm-browser-2026-11-05T03-20-57-681Z.json，RULE_FALLBACK_MODE，真实MCP查询、图表、刷新恢复通过。

## 保留失败及整改

原API地址连接失败、月度DATE_FORMAT安全映射误拒绝、新UI SQL不支持及一次模型服务不可用均保留原JSON、日志和任务，不用成功重跑覆盖。失败收据包括031249、032716以及UI03-40、03-48、03-52。

修复包括DATE_FORMAT等价AST名称、无参数PyMySQL执行中的百分号、SQL安全拒绝反馈模型纠正（总工具上限6包含拒绝）、模型7轮容纳最终报告、单次等待30秒及错误分类。数据/传输错误和总预算超时仍失败，不能伪造成功或假降级。

## 范围限制与剩余事项

使用真实官方A2A/MCP、真实隔离演示MySQL和真实配置模型服务，但数据仍为合成数据。原表没有产品ID，只能明确说明无法做产品排行；查询半年仅有约30天数据，无法真实完成完整半年/同比分析。当前只有一个A2A业务Agent，模型自主选择MCP工具与多次查询，不宣称已完成多Agent智能路由。模型原因解释属于推断，不能冒充因果事实。外部服务曾不可用，单次成功不证明普遍可靠性。

剩余最小工作：合规产品维度和足量历史数据、多个独立Agent能力与路由、更多问法及服务故障可靠性验证。自动图表的维度/指标选取仍可改善。未执行生产、Redis操作、真实业务数据接入或无关迁移。

## 变更清单

后端：core/config.py、backend/.env.example、integrations/llm/client.py（新增）、agents/intelligent.py（新增）、integrations/a2a/server.py、integrations/mcp/server.py、schemas/workflow.py、orchestration/pipeline.py、services/analysis_workflow.py、tests/unit/test_llm_analysis.py（新增）。

前端：src/App.vue、src/types.ts、src/presentation.ts、src/style.css、tests/model-presentation.test.ts（新增）。

演示：run.py、README.md；新增model-probe.py、model-tool-probe.py、llm-diagnostic.py、llm-verify.py、llm-browser-check.cjs、llm-evidence-check.py、LLM-ARCHITECTURE.md、本文、LLM-REVIEW.md、LLM-SHA256-MANIFEST.txt与独立时间戳日志/截图。受保护runtime仅保存负责人指定模型名、地址、超时和自有服务PID；未回显或更换密钥。

精确哈希见LLM-SHA256-MANIFEST.txt。历史规则报告未覆盖；原23项测试SHA256仍为2b76328fdc781a3ec045282b1441944d180445b273147108413516dac3d35128。

BCDE-P2-01 OPEN；FIX-03B-04 BLOCKED；04-P2-01 ACCEPTED — RISK ACCEPTED BY OWNER（非CLOSED）；FIX-03B-03 NOT STARTED；R1 NOT AUTHORIZED，均不改变。
