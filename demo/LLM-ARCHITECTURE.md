# 模型分析接入与运行

## 现有链路与最小改动

用户问题由 Vue 提交到 `/api/v1/sessions/{id}/messages`。workflow 保存用户消息和任务，Orchestrator 获取本机 Agent Card，通过官方 A2A SDK 调用 Business Analyst。Agent 使用官方 MCP Client 动态读取工具定义，将允许的 `execute_readonly_sql` 描述交给 OpenAI 兼容模型；模型生成参数，MCP 校验并执行查询，结果以 tool message 返回模型，最多七轮模型响应、六次工具调用。安全拒绝同样计入调用预算，并可反馈模型修正；数据库或传输失败不可修饰为查询成功。最终模型 JSON 通过结构校验，图表数值仅取真实查询数据，报告及会话原子持久化。没有新增业务数据库直连到 Agent。

统一客户端复用现有 openai 依赖，服务商通过 `LLM_PROVIDER=openai-compatible`、`OPENAI_BASE_URL`、`OPENAI_MODEL`、`OPENAI_API_KEY` 配置；支持兼容 API，不保证任意服务商参数一致。密钥仅来自进程环境或受保护本机 backend/.env，不写入代码、命令参数或报告。当前负责人指定模型 `gpt-5.6-terra`、地址 `https://zjapi.com/v1`，模型名不能单凭兼容服务商响应证明底层提供商身份。

## 配置与启动

在受保护的 `backend/.env` 或进程环境设置密钥；勿在聊天、脚本参数或版本库填写密钥。演示启动器保留随机数据库密钥和 JWT 的受限 runtime 文件。

```powershell
python demo/run.py start --model gpt-5.6-terra --model-base-url https://zjapi.com/v1
```

`start` 不会替换已有监听进程；配置更新需先验证归属，再仅重启自有 A2A 进程。不能结束未知端口进程。现有 MySQL、会话和失败任务保留；不需要重新初始化演示库。页面：http://127.0.0.1:5175。

## 安全与降级

MCP 仅接受单一 SELECT、orders/refunds 表、有限函数白名单，拒绝写入、变量、CTE/子查询/UNION/文件读取，强制 LIMIT 200，数据库账号仅 SELECT，查询执行和读取有超时。模型无数据库凭据。SQLGlot 的 DATE_FORMAT 内部名称映射和 PyMySQL 无参数执行已补充真实联调发现的兼容修复。

模型缺配、超时、服务故障或响应非法时，明确 `RULE_FALLBACK_MODE`、`model_used=false`；规则只处理原支持的单一查询，复合请求未完成部分必须披露。已发生的模型尝试与工具记录保留。MCP/数据库故障及总预算耗尽返回任务失败，不用降级掩盖数据失败，不生成假数据。成功模型报告为 `LLM_MODE`、`model_used=true`，带实际模型次数、SQL和工具结果行数。等待界面不显示虚构的阶段完成。

## 能力范围与数据限制

现有演示是单个 A2A Business Analyst 内进行模型工具决策，尚无多个独立 Agent 的模型路由。数据为原合成订单和退款，没有产品ID或产品表；模型必须说明无法给出产品排行。可询问半年，但库内数据只跨十月和十一月的一部分，不能把未返回月份当作真实零销售，更不能声称完成真实六个月或同比研究。退款比例必须披露分母，不能等同退款订单率。事实、假设和限制分别保存与展示；因果解释仍需业务证据。

## 验证

离线测试包含模拟模型和模拟工具，不代表真实模型成功；原23项协议测试完整保留。`demo/llm-verify.py` 是真实登录、A2A/MCP/MySQL、模型、多查询、持久化验证，每次生成独立UTC收据。`--restore SESSION_ID` 仅核验已有会话/报告。`demo/llm-browser-check.cjs --llm` 通过真实Edge提交；带 `--restore SESSION_ID` 只核验已存在模型报告展示与恢复，二者不得混淆。

历史规则演示的 ACCEPTANCE.md/REVIEW.md 保留不覆盖。本阶段证据与结论见 LLM-ACCEPTANCE.md 和 LLM-REVIEW.md。Redis安全问题和历史FIX状态不受本阶段改变。
