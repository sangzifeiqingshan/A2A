# DataInsight Vue 工作台

Vue 3 + TypeScript + ECharts，连接真实 FastAPI 认证、会话、分析与报告接口。页面不内置模拟查询结果。

```powershell
cd D:/A2A/frontend
npm ci
npm run dev
```

打开 `http://127.0.0.1:5173`。Vite 将 `/api` 代理到 `http://127.0.0.1:18000`；后端与分析服务必须先启动。使用后端初始化的账号登录，不在前端硬编码账号密码。Token 仅保存在当前浏览器会话的 sessionStorage，退出或遇到 401 时移除。

```powershell
npm run typecheck
npm test
npm run build
```

测试中的 fetch 与合成报告为明确标识的测试替身，仅验证客户端失败处理和持久化数据读取契约，不代表真实后端或协议验收。生产构建输出为 `dist/`，部署时需为 `/api` 配置同源反向代理；不将 Vite 开发服务器当生产部署。

已支持登录、会话创建/历史恢复、同步有界分析、结果表、柱状/趋势图、洞察、来源追踪、文本报告下载及错误状态。没有实现 SSE 或假进度，等待态仅表示请求正在执行。刷新历史会话时从后端持久化消息和报告恢复内容。
