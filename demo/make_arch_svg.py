import pathlib

W, H = 1240, 860
BG = "#ffffff"
INK = "#1f2d24"
MUTED = "#5f7654"
LINE = "#c9d6bd"

svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Microsoft YaHei, PingFang SC, sans-serif">
<rect width="{W}" height="{H}" fill="{BG}"/>

<defs>
<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
  <path d="M 0 0 L 10 5 L 0 10 z" fill="#7f9a70"/>
</marker>
<style>
  .box {{ fill:#fbfdf8; stroke:{LINE}; stroke-width:1.6; rx:10; }}
  .box2 {{ fill:#f3f8ec; stroke:#b9cdaa; stroke-width:1.6; rx:10; }}
  .title {{ font-size:17px; font-weight:700; fill:{INK}; }}
  .sub {{ font-size:13px; fill:{MUTED}; }}
  .tiny {{ font-size:12px; fill:#7d8b72; }}
  .lbl {{ font-size:12.5px; fill:#6b7d5f; }}
  .arrow {{ stroke:#7f9a70; stroke-width:1.8; fill:none; marker-end:url(#arrow); }}
</style>
</defs>

<!-- 标题 -->
<text x="40" y="46" font-size="22" font-weight="700" fill="#24361f">A2A 多 Agent 智能数据分析平台 · 架构与流程</text>
<text x="40" y="72" font-size="13" fill="#7d8b72">一次提问的执行链路：鉴权 → 任务编排 → 多 Agent 并行取数 → 指标计算 → 汇总报告 → 落库与审计</text>

<!-- 1 前端 -->
<rect class="box" x="380" y="100" width="470" height="72"/>
<text class="title" x="404" y="130">① 浏览器工作台 · Vue 3 + TypeScript + ECharts</text>
<text class="sub" x="404" y="153">自然语言提问 / 报告与图表 / 执行轨迹 / 证据索引 / 审计面板</text>

<!-- 2 API -->
<rect class="box" x="290" y="212" width="650" height="80"/>
<text class="title" x="314" y="243">② 平台 API · FastAPI</text>
<text class="sub" x="314" y="267">JWT 鉴权 · RBAC 权限 · 会话/消息 · 任务状态 · 报告持久化 · 审计写入</text>

<!-- 异步任务运行器 右侧 -->
<rect class="box2" x="980" y="212" width="220" height="150"/>
<text class="title" x="1000" y="240" font-size="15">异步任务运行器</text>
<text class="tiny" x="1000" y="264">· 202 + task_id 立即返回</text>
<text class="tiny" x="1000" y="286">· 15s 心跳</text>
<text class="tiny" x="1000" y="308">· 启动回收 TASK_STALE</text>
<text class="tiny" x="1000" y="330">· 取消 / 幂等重放</text>

<!-- 3 编排层 -->
<rect class="box" x="290" y="336" width="650" height="132"/>
<text class="title" x="314" y="366">③ 编排层 Orchestrator</text>
<text class="tiny" x="316" y="392">Agent Card 并发发现 → 模型规划（派谁/问什么）→ 并行调度 → 结果聚合</text>
<text class="tiny" x="316" y="414">口径校验：period / filters / unit / evidence_id，不一致则拒绝计算比率</text>
<text class="tiny" x="316" y="436">失败重试：20s 窗口内快速失败才重试；超时取消并记 AGENT_TIMEOUT</text>
<text class="tiny" x="316" y="458">输出：execution_status（completed/partial/failed）与 model mode 分离</text>

<!-- 平台库 右侧 -->
<rect class="box2" x="980" y="392" width="220" height="120"/>
<text class="title" x="1000" y="420" font-size="15">平台库 · MySQL</text>
<text class="tiny" x="1000" y="444">· 用户 / 角色 / 权限</text>
<text class="tiny" x="1000" y="466">· 会话 / 消息 / 任务</text>
<text class="tiny" x="1000" y="488">· 报告 / 审计日志</text>

<!-- 4 三个 Agent -->
<rect class="box2" x="180" y="512" width="300" height="104"/>
<text class="title" x="202" y="542" font-size="15">④-A 销售分析 Agent</text>
<text class="tiny" x="202" y="566">A2A 服务 · 独立 Agent Card</text>
<text class="tiny" x="202" y="588">模型多轮工具调用 · 总额/趋势</text>

<rect class="box2" x="500" y="512" width="300" height="104"/>
<text class="title" x="522" y="542" font-size="15">④-B 产品分析 Agent</text>
<text class="tiny" x="522" y="566">A2A 服务 · 独立 Agent Card</text>
<text class="tiny" x="522" y="588">排行 / 集中度 / 榜单占比</text>

<rect class="box2" x="820" y="512" width="300" height="104"/>
<text class="title" x="842" y="542" font-size="15">④-C 退款分析 Agent</text>
<text class="tiny" x="842" y="566">A2A 服务 · 独立 Agent Card</text>
<text class="tiny" x="842" y="588">退款金额 / 原因分布 / 退款率</text>

<!-- 5 MCP -->
<rect class="box" x="330" y="656" width="600" height="86"/>
<text class="title" x="354" y="686">⑤ MCP Server · 唯一数据出口（只读）</text>
<text class="sub" x="354" y="710">sqlglot AST 校验 · 单条 SELECT · 表/函数白名单 · 禁子查询与 UNION</text>
<text class="tiny" x="354" y="730">强制 LIMIT 200 · 3s 超时 · 只读账号 · 全量审计</text>

<!-- 6 DB -->
<rect class="box2" x="420" y="778" width="420" height="62"/>
<text class="title" x="444" y="805" font-size="15">⑥ 经营分析库 · MySQL（只读副本）</text>
<text class="tiny" x="444" y="826">orders / order_items / products / refunds</text>

<!-- 箭头 -->
<path class="arrow" d="M 615 172 L 615 208"/>
<path class="arrow" d="M 940 252 L 976 252"/>
<path class="arrow" d="M 615 292 L 615 332"/>
<path class="arrow" d="M 940 452 L 976 452"/>
<path class="arrow" d="M 500 468 L 380 508"/>
<path class="arrow" d="M 615 468 L 630 508"/>
<path class="arrow" d="M 730 468 L 900 508"/>
<path class="arrow" d="M 330 616 L 480 652"/>
<path class="arrow" d="M 650 616 L 640 652"/>
<path class="arrow" d="M 900 616 L 790 652"/>
<path class="arrow" d="M 630 742 L 630 774"/>

<!-- 侧注 -->
<text class="lbl" x="652" y="196">HTTPS · 轮询进度</text>
<text class="lbl" x="652" y="322">编排调用</text>
<text class="lbl" x="652" y="500">A2A JSON-RPC 并行调度</text>
<text class="lbl" x="946" y="640">MCP Tool Call</text>
</svg>
'''

pathlib.Path("D:/A2A/demo/architecture.svg").write_text(svg, encoding="utf-8")
print("svg written", len(svg))
