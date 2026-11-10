# 本地演示独立审查

审查者：独立 Reviewer Agent `/root/demo_reviewer`。日期：2026-11-05。

结论：**PASS（仅限本地、合成数据、规则规划演示闭环）**。真实 HTTP 和真实浏览器闭环已有成功证据。此结论不等同于通用 LLM 产品或生产部署最终验收。

## 范围与证据

- 只读审查 backend/src/datainsight 下 workflow API、analysis_workflow、business planner、MCP server、A2A server、orchestration pipeline，以及 frontend 展示、demo/run.py 和 demo/verify.py；本 Reviewer 仅新增本报告。
- 直接核对 `demo/logs/integration-result.json`：真实登录、三个请求成功、报告 3/4/5 可读取、任务完成、六条会话消息持久化；销售四组、30 天趋势三十组、退款四组。检查 verify.py 确认验证经 HTTP 登录、会话、消息、任务和报告接口执行，不是替换业务流水线的 Mock。
- 直接核对 `demo/logs/browser-result.json`、`demo/browser-check.cjs` 并目视检查 `demo/logs/browser-workbench.png`：Microsoft Edge 真实登录、提问分析、四行销售结果、Canvas 图表、规则模式标签、刷新后的会话恢复成功，页面脚本错误零项。脚本使用实际 UI 和 API，无路由 Mock。截图中的图表、表格、合成数据和非大模型标签清晰，未见凭据。
- 主 Agent 报告 backend API 测试四项、协议测试、前端类型检查/构建和 Vitest 通过；这些不是 Reviewer 自行执行的测试，不以此冒充独立运行记录。
- 未读取私密 `demo/.runtime.json` 的内容；未查询或操作个人共用 Redis。

## 发现及复核

1. 运行器原先复用已占用端口时身份依据不足。现有 verify_service 检查监听进程、命令和进程关系，对未知监听者拒绝复用；本地服务仍必须保持 loopback。
2. 原退款率提示与实际退款金额能力不一致。现有问题提示明确退款金额，planner 对退款率问题明确拒绝，避免无声替换指标。
3. 首次真实趋势请求失败，不应删除失败任务和日志。主 Agent 定位 SQLGlot 将 AND 同时分类为函数；现有修复仅将 Binary 运算排除函数白名单检查，单 SELECT、表白名单、危险表达式/函数拒绝和 LIMIT 200 仍保留。修复后真实 30 天趋势已成功；主 Agent 提供针对性命令 `pytest backend/tests/unit/test_demo_protocol.py -p no:cacheprovider` 的结果：23 passed。Reviewer 直接审阅了修复和新增趋势边界用例，未重复运行已通过测试。
4. 官方 A2A SDK 将请求送至 Agent，Agent 经官方 MCP SDK 访问查询工具。查询工具使用 MySQL 业务只读账号、会话只读及超时，业务查询不从 Agent 绕过 MCP。
5. API 对会话、任务和报告执行 owner 范围检查。前端普通 Vue 插值展示结果，无 v-html；图表 tooltip 使用 richText，令牌使用 sessionStorage。未据此宣称生产安全已验收。

## 保留限制和后续验收

- 当前为有边界的确定性规则规划，**未调用真实 LLM**；销售、趋势及退款金额以合成演示数据运行。前后端须持续保留这些标签，不称为通用自然语言智能分析。
- 浏览器的销售闭环和刷新恢复已具备执行证据；未声称所有问法、所有异常、所有浏览器、真实 LLM 或生产负载已验证。
- 报告与结果/消息在同一事务持久化，尚非独立可重试报告生成流程；这不影响已核验的局部闭环，但不可宣称独立报告故障恢复完成。
- 本报告不批准生产部署，不改变 `BCDE-P2-01 = OPEN`、`FIX-03B-04 = BLOCKED`，不将历史调查或 Redis 风险描述为已消除。
- 本地演示后续工作可继续推进，无须将无关历史审计问题作为开发冻结理由。
