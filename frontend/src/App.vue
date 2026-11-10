<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import AnalysisChart from './AnalysisChart.vue'
import { api, ApiError, getToken, setToken } from './api'
import { agentTraces, auditActionLabel, auditMetaSummary, auditTime, executionLabel, executionSteps, fallbackLabel, followupLabel, formatCell, messageText, metricText, modelLabel, orchestratorSummary, reportDatasets, reportFromMessage, reportInferences, reportMetrics, type AuditEvent } from './presentation'
import type { Message, Report, Session, TaskResult } from './types'

interface AgentStatus { key: string; url: string; online: boolean; name: string | null; description: string | null }

const signedIn = ref(Boolean(getToken()))
const username = ref('')
const password = ref('')
const displayName = ref('')
const sessions = ref<Session[]>([])
const selectedId = ref<string | null>(null)
const messages = ref<Message[]>([])
const reports = ref<Report[]>([])
const question = ref('')
const busy = ref(false)
const progressText = ref('')
const loading = ref(false)
const loginBusy = ref(false)
const error = ref('')
const loginError = ref('')
const selected = computed(() => sessions.value.find(session => session.id === selectedId.value))
const agents = ref<AgentStatus[]>([])
const auditOpen = ref(false)
const auditBusy = ref(false)
const auditError = ref('')
const auditEvents = ref<AuditEvent[]>([])

async function openAudit() {
  auditOpen.value = true
  auditBusy.value = true
  auditError.value = ''
  try {
    const response = await api<{ items: AuditEvent[] }>('/audit-logs?page_size=20')
    auditEvents.value = response.items
  } catch (value) {
    auditEvents.value = []
    auditError.value = value instanceof ApiError && value.status === 403
      ? '当前账号没有审计查看权限。'
      : readableError(value)
  } finally {
    auditBusy.value = false
  }
}
const prompts = [
  '最近半年各品类销售表现如何，哪个产品最值得加推？',
  '分析最近6个月的产品销售排行和退款情况',
  '各渠道销售趋势和退款金额率是多少？',
]
const questions = computed(() => messages.value.filter(message => message.role === 'user').map(messageText).filter(Boolean))

function readableError(value: unknown): string {
  return value instanceof ApiError ? value.message : '请求未完成，请稍后重试。'
}

function resetAuth() {
  signedIn.value = false
  setToken(null)
  sessions.value = []
  messages.value = []
  reports.value = []
  selectedId.value = null
  password.value = ''
}

async function loadSessions() {
  const result = await api<{ items: Session[] }>('/sessions')
  sessions.value = result.items
}

async function loadAgents(attempt = 0) {
  try {
    const response = await api<{ items: AgentStatus[] }>('/agents')
    agents.value = response.items
  } catch {
    // A cold API start can fail the first discovery; retry once before showing offline.
    if (attempt < 1) {
      window.setTimeout(() => void loadAgents(attempt + 1), 1200)
      return
    }
    agents.value = []
  }
}

async function restoreAccount() {
  if (!getToken()) return
  try {
    const user = await api<{ username: string }>('/auth/me')
    displayName.value = user.username
    await loadSessions()
    await loadAgents()
    signedIn.value = true
  } catch (value) {
    if (value instanceof ApiError && value.status === 401) resetAuth()
    else error.value = readableError(value)
  }
}

async function login() {
  loginBusy.value = true
  loginError.value = ''
  try {
    const response = await api<{ access_token: string }>('/auth/login', {
      method: 'POST', body: JSON.stringify({ username: username.value.trim(), password: password.value }),
    })
    setToken(response.access_token)
    password.value = ''
    signedIn.value = true
    await restoreAccount()
  } catch (value) {
    loginError.value = value instanceof ApiError && value.status === 401 ? '用户名或密码不正确，或账号不可用。' : readableError(value)
  } finally { loginBusy.value = false }
}

function newSession() {
  if (busy.value || loading.value) return
  selectedId.value = null
  messages.value = []
  reports.value = []
  error.value = ''
  question.value = ''
}

async function openSession(session: Session) {
  if (busy.value || loading.value) return
  loading.value = true
  error.value = ''
  selectedId.value = session.id
  messages.value = []
  reports.value = []
  try {
    const response = await api<{ items: Message[] }>(`/sessions/${encodeURIComponent(session.id)}/messages`)
    messages.value = response.items
    const restored: Report[] = []
    for (const message of response.items) {
      if (message.role === 'user') continue
      const inline = reportFromMessage(message)
      if (inline) { restored.push(inline); continue }
      const reportId = message.content.report_id
      if (typeof reportId === 'string' || typeof reportId === 'number') {
        restored.push(await api<Report>(`/reports/${encodeURIComponent(String(reportId))}`))
        continue
      }
      const taskId = message.content.task_id
      if (typeof taskId === 'string') {
        const task = await api<TaskResult>(`/tasks/${encodeURIComponent(taskId)}`)
        if (task.status === 'completed' && task.report) restored.push(task.report)
      }
    }
    reports.value = restored
  } catch (value) { error.value = readableError(value) }
  finally { loading.value = false }
}

async function waitForTask(taskId: string): Promise<TaskResult> {
  const deadline = Date.now() + 320000
  while (Date.now() < deadline) {
    const task = await api<TaskResult>(`/tasks/${encodeURIComponent(taskId)}`)
    const stage = String((task.progress as Record<string, unknown> | undefined)?.stage ?? '')
    progressText.value = task.status === 'running'
      ? (stage === 'running' ? '分析进行中，可先离开页面，稍后回来查看' : '任务排队中')
      : ''
    if (task.status !== 'running') return task
    await new Promise(resolve => window.setTimeout(resolve, 1500))
  }
  throw new ApiError(0, 'TASK_POLL_TIMEOUT', '任务仍在执行，刷新会话可查看最新结果。')
}

async function submit() {
  const content = question.value.trim()
  if (!content || busy.value || loading.value) return
  busy.value = true
  error.value = ''
  try {
    if (!selectedId.value) {
      const created = await api<Session>('/sessions', { method: 'POST', body: '{}' })
      selectedId.value = created.id
      sessions.value.unshift(created)
    }
    let result = await api<TaskResult>(`/sessions/${encodeURIComponent(selectedId.value)}/messages`, {
      method: 'POST',
      headers: { Prefer: 'respond-async' },
      body: JSON.stringify({ content }),
    })
    if (result.status === 'running') result = await waitForTask(result.task_id)
    question.value = ''
    progressText.value = ''
    const history = await api<{ items: Message[] }>(`/sessions/${encodeURIComponent(selectedId.value)}/messages`)
    messages.value = history.items
    if (result.status === 'completed' && result.report) reports.value.push(result.report)
    else if (result.status === 'running') error.value = '任务已提交，仍在后台执行。刷新会话可查看结果。'
    else error.value = '本次分析未完成，失败状态已保留。请确认分析服务和数据源可用后重试。'
    await loadSessions()
    await loadAgents()
  } catch (value) {
    error.value = readableError(value)
    if (selectedId.value) {
      try {
        const history = await api<{ items: Message[] }>(`/sessions/${encodeURIComponent(selectedId.value)}/messages`)
        messages.value = history.items
      } catch { /* keep the original error */ }
    }
  } finally {
    busy.value = false
    progressText.value = ''
  }
}

function exportReport(report: Report) {
  const body = [report.title, '', modelLabel(report.content), fallbackLabel(report.content), report.content.data_range ?? '', report.content.summary, '', ...report.content.findings.map(item => `- ${item}`), ...(report.content.facts ?? []).map(item => `事实：${item}`), ...reportInferences(report.content).map(item => `推断：${item}`), ...(report.content.limitations ?? []).map(item => `限制：${item}`), '', ...reportDatasets(report.content).flatMap(dataset => [dataset.title, dataset.columns.join('\t'), ...dataset.rows.map(row => row.map(formatCell).join('\t'))]), '', '执行记录：', JSON.stringify(report.content.steps ?? [], null, 2), '数据来源：', JSON.stringify(report.content.provenance, null, 2)].join('\n')
  const url = URL.createObjectURL(new Blob([body], { type: 'text/plain;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `经营分析-${report.id}.txt`
  link.click()
  URL.revokeObjectURL(url)
}

function sourceLabel(report: Report): string {
  const provenance = report.content.provenance
  const text = JSON.stringify(provenance).toLowerCase()
  if (text.includes('synthetic') || text.includes('demo')) return '合成演示数据'
  return '查询结果 · 来源详见追踪信息'
}

onMounted(() => {
  window.addEventListener('datainsight:unauthorized', resetAuth)
  void restoreAccount()
})
onBeforeUnmount(() => window.removeEventListener('datainsight:unauthorized', resetAuth))
</script>

<template>
  <main v-if="!signedIn" class="login-page">
    <section class="login-story">
      <a class="brand light" href="/" aria-label="DataInsight 首页"><span class="brand-mark">D<span>↗</span></span> DataInsight</a>
      <div class="story-copy">
        <span class="eyebrow">从经营问题，到有据可循的答案</span>
        <h1>让每一次决策，<br />都有数据支撑。</h1>
        <p>把复杂查询交给分析助手，<br />在一个工作台里看清趋势、发现机会。</p>
        <div class="story-grid"><span><b>01</b> 提出问题</span><span><b>02</b> 安全查询</span><span><b>03</b> 查看洞察</span></div>
      </div>
      <p class="story-foot">A2A 智能数据分析系统 · 经营分析工作台</p>
    </section>
    <section class="login-side">
      <form class="login-form" @submit.prevent="login">
        <span class="eyebrow green">欢迎回来</span>
        <h2>登录你的工作台</h2>
        <p class="muted">使用项目管理员提供的账号继续。</p>
        <label for="username">用户名</label>
        <input id="username" v-model="username" autocomplete="username" required maxlength="64" placeholder="请输入用户名" :disabled="loginBusy" />
        <label for="password">密码</label>
        <input id="password" v-model="password" type="password" autocomplete="current-password" required placeholder="请输入密码" :disabled="loginBusy" />
        <p v-if="loginError" class="error" role="alert">{{ loginError }}</p>
        <button class="primary login-submit" type="submit" :disabled="loginBusy">{{ loginBusy ? '正在登录…' : '进入工作台' }} <span aria-hidden="true">↗</span></button>
        <p class="login-note">经营数据仅通过受控查询访问。请妥善保管账号。</p>
      </form>
    </section>
  </main>

  <div v-else class="workspace">
    <aside class="sidebar">
      <a class="brand" href="/" @click.prevent="newSession"><span class="brand-mark">D<span>↗</span></span> DataInsight</a>
      <p class="sidebar-caption">智能经营分析</p>
      <button class="new-session" :disabled="busy || loading" @click="newSession"><span aria-hidden="true">＋</span> 新建分析</button>
      <div class="history-heading">最近会话 <span>{{ sessions.length }}</span></div>
      <nav class="session-list" aria-label="历史会话">
        <button v-for="session in sessions" :key="session.id" :class="['session-item', { active: selectedId === session.id }]" :disabled="busy || loading" :title="session.title || '新的经营分析'" @click="openSession(session)">
          <span class="session-icon" aria-hidden="true">◷</span><span class="session-title">{{ session.title || '新的经营分析' }}</span>
          <small v-if="(session.report_count ?? 0) > 0" class="session-count">{{ session.report_count }}</small>
        </button>
        <p v-if="!sessions.length" class="empty-history">首次分析后，会话将保存在这里。</p>
      </nav>
      <div class="history-heading">分析 Agent <span>{{ agents.filter(agent => agent.online).length }}/{{ agents.length }}</span></div>
      <nav class="agent-list" aria-label="分析 Agent 状态">
        <div v-for="agent in agents" :key="agent.key" :class="['agent-item', { offline: !agent.online }]">
          <i aria-hidden="true" /><span>{{ agent.name || agent.key }}</span><small>{{ agent.online ? '在线' : '离线' }}</small>
        </div>
        <p v-if="!agents.length" class="empty-history">Agent 目录暂不可用。</p>
      </nav>
      <button class="audit-trigger" @click="openAudit">☰ 操作记录</button>
      <div class="sidebar-bottom"><span class="avatar">{{ (displayName || 'U').slice(0, 1).toUpperCase() }}</span><div><strong>{{ displayName || '当前用户' }}</strong><small>个人分析空间</small></div><button class="logout" title="退出登录" aria-label="退出登录" @click="resetAuth">↪</button></div>
    </aside>
    <main class="main-panel">
      <header class="topbar"><div><span class="breadcrumb">工作空间</span><span class="divider">/</span><strong>{{ selected?.title || '新的经营分析' }}</strong></div><span class="connection"><i /> 分析工作台</span></header>
      <div class="workspace-body">
        <section :class="['intro', { compact: reports.length || questions.length }]">
          <span class="eyebrow green">DATA TO DECISION</span>
          <h1>{{ reports.length || questions.length ? '经营分析' : '今天，想从数据中了解什么？' }}</h1>
          <p>用自然语言提出经营问题，查看查询结果、趋势图表和可追溯的分析报告。</p>
        </section>

        <p v-if="error" class="error workspace-error" role="alert">{{ error }} <button v-if="selected" class="text-button" :disabled="busy || loading" @click="openSession(selected)">刷新会话</button></p>
        <div v-if="loading" class="loading-panel" role="status"><span class="spinner" /> 正在恢复会话与分析结果…</div>

        <section v-if="!questions.length && !reports.length && !loading" class="suggestions" aria-label="分析示例">
          <button v-for="(prompt, index) in prompts" :key="prompt" :disabled="busy" @click="question = prompt"><span class="suggestion-symbol" aria-hidden="true">{{ ['▥', '↗', '↻'][index] }}</span><span>{{ prompt }}</span><span class="suggestion-arrow" aria-hidden="true">↗</span></button>
        </section>

        <section v-if="questions.length" class="question-trail" aria-label="会话问题"><span>本次会话</span><p v-for="(item, index) in questions" :key="index">{{ item }}</p></section>

        <article v-for="report in reports" :key="report.id" class="report">
          <div class="report-heading"><div><span class="eyebrow green">分析报告</span><h2>{{ report.title }}</h2></div><button class="secondary" @click="exportReport(report)">导出报告 ↓</button></div>
          <div class="report-meta"><span class="badge">{{ sourceLabel(report) }}</span><span class="badge">{{ modelLabel(report.content) }}</span>
            <span v-if="executionLabel(report.content)" :class="['badge', 'exec-badge', report.content.execution_status ?? '']">{{ executionLabel(report.content) }}</span>
            <span v-if="followupLabel(report.content)" class="badge followup">{{ followupLabel(report.content) }}</span><span>报告 #{{ report.id }}</span><span>已保存至当前会话</span></div>
          <p v-if="fallbackLabel(report.content)" class="fallback-note" role="status">{{ fallbackLabel(report.content) }}</p>
          <p class="report-summary">{{ report.content.summary }}</p>
          <p v-if="report.content.data_range" class="data-range"><strong>数据范围：</strong>{{ report.content.data_range }}</p>
          <div v-if="reportMetrics(report.content).length" class="metrics" aria-label="关键指标">
            <div v-for="metric in reportMetrics(report.content)" :key="metric.key" class="metric-card">
              <span>{{ metric.label }}</span>
              <strong>{{ metricText(metric) }}</strong>
              <small>{{ metric.definition }}</small>
            </div>
          </div>
          <section v-if="agentTraces(report.content).length" class="agent-collab">
            <div class="section-heading"><h3>协作 Agent</h3><span>{{ orchestratorSummary(report.content) }}</span></div>
            <div class="agent-cards">
              <article v-for="agent in agentTraces(report.content)" :key="agent.key" :class="['agent-card', agent.status]">
                <header><strong>{{ agent.name }}</strong><span class="agent-head"><span v-if="(agent.attempts ?? 1) > 1" class="agent-retry">重试 {{ (agent.attempts ?? 1) - 1 }} 次</span><span class="agent-status">{{ agent.status === 'completed' ? '已完成' : '失败' }}</span></span></header>
                <p v-if="agent.task" class="agent-task">{{ agent.task }}</p>
                <ul>
                  <li>模式：{{ agent.mode || '未记录' }}</li>
                  <li>模型调用 {{ agent.model_calls ?? 0 }} 次 · MCP 查询 {{ agent.tool_calls ?? 0 }} 次</li>
                  <li>返回 {{ agent.rows ?? 0 }} 行 · {{ agent.elapsed_ms ?? 0 }} ms</li>
                </ul>
                <small v-if="agent.error_code">{{ agent.error_code }}<span v-if="agent.stage && agent.stage !== 'unknown'"> · 阶段 {{ agent.stage }}</span></small>
              </article>
            </div>
          </section>
          <div v-if="report.content.findings?.length" class="findings"><h3>关键洞察</h3><ul><li v-for="(finding, index) in report.content.findings" :key="index">{{ finding }}</li></ul></div>
          <section v-if="report.content.facts?.length" class="findings"><h3>数据直接支持的事实</h3><ul><li v-for="(fact, index) in report.content.facts" :key="index">{{ fact }}</li></ul></section>
          <section v-if="reportInferences(report.content).length" class="findings"><h3>可能解释 · 尚非已证实原因</h3><ul><li v-for="(inference, index) in reportInferences(report.content)" :key="index">{{ inference }}</li></ul></section>
          <section v-if="report.content.metric_issues?.length" class="metric-issues" role="status"><h3>指标口径校验未通过</h3><ul><li v-for="issue in report.content.metric_issues" :key="issue.code + issue.message">{{ issue.message }}<small>{{ issue.code }}</small></li></ul><p>这些指标未被计算，而不是被算成 0。</p></section>
          <section v-if="report.content.recommendations?.length" class="findings recommendations"><h3>建议 · 基于以上事实的行动建议</h3><ul><li v-for="(item, index) in report.content.recommendations" :key="index">{{ item }}</li></ul><p>建议不是查询结果，请结合业务判断后采用。</p></section>
          <section v-if="report.content.limitations?.length" class="findings"><h3>数据范围与限制</h3><ul><li v-for="(limitation, index) in report.content.limitations" :key="index">{{ limitation }}</li></ul></section>
          <div v-if="report.content.charts?.length" class="charts"><AnalysisChart v-for="(chart, index) in report.content.charts" :key="index" :spec="chart" /></div>
          <section v-for="(dataset, datasetIndex) in reportDatasets(report.content)" :key="datasetIndex" class="table-section"><div class="section-heading"><h3>{{ dataset.title }}</h3><span>{{ dataset.rows.length }} 行</span></div><div class="table-scroll"><table><thead><tr><th v-for="(column, index) in dataset.columns" :key="index" scope="col">{{ column }}</th></tr></thead><tbody><tr v-for="(row, rowIndex) in dataset.rows" :key="rowIndex"><td v-for="(cell, colIndex) in row" :key="colIndex">{{ formatCell(cell) }}</td></tr></tbody></table><p v-if="!dataset.rows.length" class="empty-table">本次查询没有返回数据。</p></div></section>
          <section v-if="executionSteps(report.content).length" class="execution-steps"><h3>实际执行记录</h3><ol><li v-for="(step, index) in executionSteps(report.content)" :key="index"><strong>{{ step.agent }}</strong><span>{{ step.status }}</span><small>{{ step.detail }}</small></li></ol><p>记录来自本次返回结果；未列出的步骤不代表执行成功。</p></section>
          <details v-if="report.content.evidence?.length" class="provenance evidence"><summary>查看证据索引（{{ report.content.evidence.length }} 条查询）</summary><ul class="evidence-list"><li v-for="item in report.content.evidence" :key="item.evidence_id"><strong>{{ item.evidence_id }}</strong><span>{{ item.agent_name }} · {{ item.title }}</span><small>{{ item.period || '时间范围未记录' }} · {{ item.row_count }} 行 · {{ item.columns.join('、') }}</small></li></ul></details>
          <details class="provenance"><summary>查看数据来源与执行追踪</summary><p>规则分析或模型分析以实际返回的来源字段为准；演示数据不代表真实经营数据。</p><pre>{{ JSON.stringify(report.content.provenance, null, 2) }}</pre></details>
        </article>

        <div v-if="busy" class="running-state" role="status"><span class="spinner" /><div><strong>分析请求处理中</strong><p>{{ progressText || '已提交后台任务，正在等待服务返回。模型模式、Agent 与 MCP 的实际执行状态将在结果中展示。' }}</p></div></div>

        <form class="composer" @submit.prevent="submit">
          <label class="sr-only" for="question">输入经营问题</label>
          <textarea id="question" v-model="question" rows="3" maxlength="4000" placeholder="例如：各个商品品类的销售额表现如何？也可以继续追问：那退款呢？" :disabled="busy || loading" @keydown.ctrl.enter.prevent="submit" @keydown.meta.enter.prevent="submit" />
          <div class="composer-footer"><span>经营分析 · Ctrl / ⌘ + Enter 提交</span><button class="primary" type="submit" :disabled="!question.trim() || busy || loading">{{ busy ? '分析中…' : '开始分析' }} <span aria-hidden="true">↑</span></button></div>
        </form>
        <p class="workspace-note">分析结果来自实际查询。请结合数据范围与业务口径审阅报告。</p>
      </div>
    </main>

    <div v-if="auditOpen" class="audit-backdrop" @click.self="auditOpen = false">
      <section class="audit-panel" role="dialog" aria-label="操作记录">
        <header><h2>操作记录</h2><button class="audit-close" aria-label="关闭" @click="auditOpen = false">✕</button></header>
        <p class="audit-note">仅显示当前账号最近 20 条操作，按时间倒序。</p>
        <div v-if="auditBusy" class="audit-loading">正在读取…</div>
        <p v-else-if="auditError" class="error">{{ auditError }}</p>
        <ul v-else class="audit-list">
          <li v-for="event in auditEvents" :key="event.id">
            <span class="audit-time">{{ auditTime(event.created_at) }}</span>
            <strong>{{ auditActionLabel(event.action) }}</strong>
            <span class="audit-meta">{{ auditMetaSummary(event.metadata) }}</span>
            <small>{{ event.resource_type }} #{{ event.resource_id.slice(0, 8) }}</small>
          </li>
          <li v-if="!auditEvents.length" class="empty-history">暂无操作记录。</li>
        </ul>
      </section>
    </div>
  </div>
</template>
