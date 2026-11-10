# 本地可运行演示

当前已升级为**真实多 Agent 经营分析**：3 个独立 A2A Agent（销售 / 产品 / 退款）由编排层并行调度，全部业务数据经官方 MCP SDK 只读查询，指标由后端确定性计算。设计与口径见 [../docs/multi-agent.md](../docs/multi-agent.md)，本轮验收见 [MULTI-AGENT-ACCEPTANCE.md](MULTI-AGENT-ACCEPTANCE.md)。模型接入见 [LLM-ARCHITECTURE.md](LLM-ARCHITECTURE.md)。

打开 http://127.0.0.1:5173 。登录账号保存在本机受限访问的 `demo/.runtime.json`，不要提交、复制到报告或公开分享该文件。

## 一键启动（面试演示用）

双击项目根目录的 **`启动演示.bat`**：自动检查并启动 Docker、演示数据库、6 个服务，逐个端口自检，然后打开 http://127.0.0.1:5173 。

- 缺模型密钥时会明确提示「将走规则降级」，演示仍可进行；
- 端口被其它程序占用时会拒绝覆盖并给出提示；
- 启动窗口可最小化，但不要关闭（关闭会停止演示）；
- 停止：双击 **`停止演示.bat`**；连数据库一起停：`停止演示.bat -StopDatabase`。

脚本只操作带本项目归属标签的容器，不会停止或删除其它容器、网络与数据。

## 服务

| 服务 | 端口 | 说明 |
| --- | --- | --- |
| web | 5173 | Vue 3 工作台 |
| api | 18000 | 平台 API（会话、任务、报告、`/api/v1/agents`） |
| mcp | 8765 | 官方 MCP 只读经营查询 |
| a2a | 8766 | 销售分析 Agent |
| a2a_product | 8767 | 产品分析 Agent |
| a2a_refund | 8768 | 退款分析 Agent |

已有环境恢复服务：

```powershell
python demo/run.py start
```

由外部进程管理器托管时，可单独前台启动某个服务（不打印凭据）：

```powershell
python demo/serve.py api
python demo/serve.py a2a_product
```

首次在本机建立独立演示环境才使用 `backend/.venv/Scripts/python.exe -B demo/run.py up`；需要 Docker 和已安装的后端、前端依赖。该命令创建带归属标签的专用 MySQL 容器，通过 Alembic 建表，并用 `demo/seed_business.py` 生成覆盖约 182 天、含产品维度与订单明细的合成经营数据；不使用既有 Redis。端口冲突时拒绝替换不明服务。

## 可提问示例

- `分析最近半年各品类与产品的销售表现，指出最值得加推的产品，并说明退款金额和退款金额率。`
- `最近6个月产品销售排行和退款情况`
- `各渠道销售趋势和退款金额率是多少？`

同一会话内可以继续追问，系统会承接上一份报告：先问 `最近半年产品销售排行前三名是哪些？`，再问 `那退款呢` —— 追问会自动路由到退款 Agent，报告上显示「承接上文 1 轮」徽标。

侧边栏的「操作记录」按钮会打开审计面板，显示当前账号最近的分析提交/完成/失败记录（需要 `audit:read` 权限，演示管理员账号具备）。会话列表按最近活动排序，并显示每个会话已生成的报告数。

模型不可用时会明确降级并标注 `MULTI_AGENT_RULE_MODE` / `MULTI_AGENT_MIXED_MODE`；已成功执行的查询结果会保留，不会被丢弃成单条规则查询。

## 验证

```powershell
backend/.venv/Scripts/python.exe -B demo/multi-agent-verify.py
backend/.venv/Scripts/python.exe -B demo/multi-agent-verify.py --restore <session_id>
backend/.venv/Scripts/python.exe -B demo/followup-verify.py
backend/.venv/Scripts/python.exe -B demo/async-verify.py
backend/.venv/Scripts/python.exe -B demo/eval-suite.py
backend/.venv/Scripts/python.exe -B demo/model-latency-probe.py --runs 8 --concurrency 1
node demo/multi-agent-browser-check.cjs
node demo/multi-agent-browser-check.cjs --followup
```

验证会新增演示会话、任务及报告，不清理历史失败记录。结果、截图在 `demo/logs/`。旧的单 Agent 脚本 `demo/verify.py`、`demo/llm-verify.py`、`demo/browser-check.cjs` 作为历史基线保留。

本地演示可运行不代表生产部署验收，也不改变历史 Redis 安全问题的 OPEN 状态。
