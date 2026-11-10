# A2A 与 MCP 协议设计

## 验证状态

P1-STEP-01 已完成隔离实验，STEP-02 有正式后端安装/导入历史证据，详见 `sdk-validation.md`、`testing.md`。当前 `../backend/pyproject.toml` 与 `uv.lock` 锁定 A2A SDK 1.3.0、MCP SDK 2.3.0。本阶段只读取这些证据，没有重新导入、联网或运行协议测试。Card、消息、Task 响应、MCP 工具发现/schema/调用及组合通信有实验记录；取消、推送、gRPC、stdio、复杂 schema 等未完整验证。正式经营工具及业务 Agent 集成仍未实现，必要能力由 P3/P4 对应工作包实际验证。

## A2A

目标中每个可发现 Agent 发布 Agent Card，字段与 API 以锁定 SDK 和实验证据为准，正式可信配置及校验归 P4-01。P0 的统一 Task 字段清单表达平台封装意图，不是官方 SDK 原生 Task schema。平台 task/step/attempt 与远端 A2A Task 不默认一一等同，P4-02 负责关联和映射；MCP query_id 也不等于平台主键。correlation_id 用于跨 API/A2A/MCP/审计追踪，当前只有 API 及相关管理审计路径，不声称已贯穿未实现组件。

历史示例 `submitted → working → completed|failed|canceled` 不是正式平台状态机。远端状态、错误、超时与取消映射由 P4-02 验证；平台状态约束由 P2-02 定义，派发与转换执行归 P5-01，是否采用 Celery/Outbox 仍待论证。重试幂等键作用域和取消传播细节尚未决定，不能将历史示例当成已实现机制。错误结构 `{code,message,retryable,details,correlation_id}` 为目标封装，非 SDK 原生保证。

Agent 返回成功不等于平台任务 completed：必需分析步骤成功、结构化结果由平台耐久保存并可授权读取后才可完成。保存失败记录持久化阶段错误，保留远端尝试事实；报告有独立状态并绑定确定结果版本，报告失败不回退已完成分析。事件须在对应持久化提交后发布。详细边界与责任见 `api-contract.md`、`architecture.md`，精确 schema 留后续设计。

## MCP 边界

MCP Server 是经营库访问入口；经营分析 Agent 只能通过 MCP Client 调用 Tool，不得直连经营库，也不得直连平台业务库。平台应用服务负责平台存储。Server 的目标包括身份/权限、表白名单、SQL AST 检查、单条 SELECT、禁止 DDL/DML/多语句/危险函数、行数和超时限制、脱敏、审计和速率限制；这些安全能力随 P3 工具验收。多租户属扩展，不因历史描述纳入 MVP。

## Tool Schema 草案

实验已验证 SDK 工具注册入口；正式工具 schema 仍由 P3-03～05 确认。下表是 P0 的输入输出摘要，不是完整可执行 JSON Schema，也不是七个工具已经实现的证据：

| Tool | 输入 | 输出 |
| --- | --- | --- |
| `list_tables` | `{namespace?: string, include_views?: boolean}` | `{tables:[{name,description,columns_count}]}` |
| `get_table_schema` | `{table_name: string}` | `{table:{name,columns[],primary_key[],foreign_keys[]}}` |
| `search_schema` | `{query: string, limit?: integer}` | `{matches:[{object_type,name,description,relevance}]}` |
| `get_metric_definition` | `{metric_name: string}` | `{metric:{name,definition,formula,dimensions[],time_grain,filters[],version}}` |
| `execute_readonly_sql` | `{sql:string, params?:object, reason?:string, max_rows?:integer, timeout_ms?:integer}` | `{contract_version,columns[],rows[],row_count,truncated,execution_ms,query_id,correlation_id}` |
| `get_table_statistics` | `{table_name:string,date_range?:{start,end},dimensions?:string[]}` | `{table_name,rows[],metrics[],generated_at}` |
| `get_date_range_statistics` | `{table_names[],start_date,end_date,metrics[],group_by?:string[]}` | `{series:[{date,metrics:object}],definitions_version}` |

服务端不得信任客户端行数/超时参数，必须裁剪上限。P3-04 负责确认 MySQL 只读 SELECT 方言、参数绑定、默认/最大行数与超时；目标拒绝分类包括 `PARSE_ERROR`、`NON_READ_ONLY`、`TABLE_NOT_ALLOWED`、`FUNCTION_NOT_ALLOWED`、`LIMIT_EXCEEDED` 和 `TIMEOUT`。Tool 错误封装目标为 `{code,message,retryable,request_id,correlation_id}`，权限失败不得泄露表或 SQL 细节。精确 schema 与 SDK 错误映射尚待验证。

## 契约对齐与测试

SQL Agent 输出引用 MCP query_id 和受限结果；Analysis 消费 dataset schema；Insight 消费 analysis schema；Report 消费 insight 和 artifacts，均为目标链路。P3/P4 负责相应 SDK、安全、身份、超时与取消测试，P5 验证真实分析闭环；不能把隔离实验当成这些能力已验收。Mock 必须明确标记。本阶段不运行协议测试。
