import type { AgentTrace, Analysis, EvidenceRef, Message, Metric, MetricIssue, Report } from './types'

export function messageText(message: Message): string {
  for (const key of ['content', 'text', 'question', 'summary']) {
    const value = message.content[key]
    if (typeof value === 'string') return value
  }
  return ''
}

export function analysisFrom(value: unknown): Analysis | null {
  if (!value || typeof value !== 'object') return null
  const candidate = value as Record<string, unknown>
  if (typeof candidate.summary !== 'string' || !Array.isArray(candidate.columns) || !Array.isArray(candidate.rows)) return null
  return {
    summary: candidate.summary,
    columns: candidate.columns.filter((item): item is string => typeof item === 'string'),
    rows: candidate.rows.filter(Array.isArray),
    charts: Array.isArray(candidate.charts) ? candidate.charts as Analysis['charts'] : [],
    findings: Array.isArray(candidate.findings) ? candidate.findings.filter((item): item is string => typeof item === 'string') : [],
    provenance: candidate.provenance && typeof candidate.provenance === 'object' ? candidate.provenance as Record<string, unknown> : {},
    steps: Array.isArray(candidate.steps) ? candidate.steps as Analysis['steps'] : [],
    datasets: Array.isArray(candidate.datasets) ? candidate.datasets.filter((item) => item && Array.isArray(item.columns) && Array.isArray(item.rows)) : [],
    facts: stringList(candidate.facts),
    inferences: stringList(candidate.inferences ?? candidate.hypotheses),
    hypotheses: stringList(candidate.hypotheses),
    limitations: stringList(candidate.limitations),
    data_range: typeof candidate.data_range === 'string' ? candidate.data_range : undefined,
    metrics: metricList(candidate.metrics),
    execution_status: candidate.execution_status === 'partial' || candidate.execution_status === 'failed'
      ? candidate.execution_status
      : candidate.execution_status === 'completed' ? 'completed' : undefined,
    recommendations: stringList(candidate.recommendations),
    metric_issues: metricIssueList(candidate.metric_issues),
    evidence: evidenceList(candidate.evidence),
    agents: agentList(candidate.agents),
  }
}

function metricList(value: unknown): Metric[] {
  if (!Array.isArray(value)) return []
  return value.flatMap(item => {
    if (!item || typeof item !== 'object') return []
    const metric = item as Record<string, unknown>
    if (typeof metric.label !== 'string' || typeof metric.value !== 'number' || !Number.isFinite(metric.value)) return []
    return [{
      key: typeof metric.key === 'string' ? metric.key : metric.label,
      label: metric.label,
      value: metric.value,
      unit: typeof metric.unit === 'string' ? metric.unit : '',
      definition: typeof metric.definition === 'string' ? metric.definition : '',
    }]
  })
}

function metricIssueList(value: unknown): MetricIssue[] {
  if (!Array.isArray(value)) return []
  return value.flatMap(item => {
    if (!item || typeof item !== 'object') return []
    const issue = item as Record<string, unknown>
    if (typeof issue.code !== 'string' || typeof issue.message !== 'string') return []
    return [{
      code: issue.code,
      message: issue.message,
      metrics: Array.isArray(issue.metrics) ? issue.metrics.filter((m): m is string => typeof m === 'string') : [],
    }]
  })
}

function evidenceList(value: unknown): EvidenceRef[] {
  if (!Array.isArray(value)) return []
  return value.flatMap(item => {
    if (!item || typeof item !== 'object') return []
    const ref = item as Record<string, unknown>
    if (typeof ref.evidence_id !== 'string') return []
    return [{
      evidence_id: ref.evidence_id,
      agent: typeof ref.agent === 'string' ? ref.agent : '',
      agent_name: typeof ref.agent_name === 'string' ? ref.agent_name : '',
      title: typeof ref.title === 'string' ? ref.title : '',
      period: typeof ref.period === 'string' ? ref.period : '',
      columns: Array.isArray(ref.columns) ? ref.columns.filter((c): c is string => typeof c === 'string') : [],
      row_count: typeof ref.row_count === 'number' ? ref.row_count : 0,
    }]
  })
}

export function executionLabel(analysis: Analysis): string {
  const status = analysis.execution_status
    ?? (analysis.provenance.execution_status as string | undefined)
  if (status === 'partial') return '部分 Agent 完成'
  if (status === 'failed') return '执行失败'
  if (status === 'completed') return '全部 Agent 完成'
  return ''
}

export function agentList(value: unknown): AgentTrace[] {
  if (!Array.isArray(value)) return []
  return value.flatMap(item => {
    if (!item || typeof item !== 'object') return []
    const agent = item as Record<string, unknown>
    if (typeof agent.key !== 'string' && typeof agent.name !== 'string') return []
    return [{
      key: typeof agent.key === 'string' ? agent.key : String(agent.name),
      name: typeof agent.name === 'string' ? agent.name : String(agent.key),
      status: typeof agent.status === 'string' ? agent.status : 'unknown',
      mode: typeof agent.mode === 'string' ? agent.mode : undefined,
      url: typeof agent.url === 'string' ? agent.url : undefined,
      model_calls: typeof agent.model_calls === 'number' ? agent.model_calls : undefined,
      tool_calls: typeof agent.tool_calls === 'number' ? agent.tool_calls : undefined,
      rows: typeof agent.rows === 'number' ? agent.rows : undefined,
      elapsed_ms: typeof agent.elapsed_ms === 'number' ? agent.elapsed_ms : undefined,
      task: typeof agent.task === 'string' ? agent.task : undefined,
      reason: typeof agent.reason === 'string' ? agent.reason : undefined,
      error_code: typeof agent.error_code === 'string' ? agent.error_code : null,
      attempts: typeof agent.attempts === 'number' ? agent.attempts : undefined,
    }]
  })
}

function stringList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []
}

export function modelLabel(analysis: Analysis): string {
  const provenance = analysis.provenance
  if (provenance.mode === 'MULTI_AGENT_LLM_MODE') return '多 Agent 大模型协作 · MULTI_AGENT_LLM_MODE'
  if (provenance.mode === 'MULTI_AGENT_MIXED_MODE') return '多 Agent 协作（含规则降级）· MULTI_AGENT_MIXED_MODE'
  if (provenance.mode === 'MULTI_AGENT_RULE_MODE') return '多 Agent 规则模式 · MULTI_AGENT_RULE_MODE'
  if (provenance.mode === 'RULE_FALLBACK_MODE') return '规则降级 · RULE_FALLBACK_MODE'
  if (provenance.mode === 'LLM_MODE' && provenance.model_used === true) return '大模型分析 · LLM_MODE'
  if (provenance.model_used === false) return '规则分析 · 非大模型生成'
  const text = JSON.stringify(provenance).toLowerCase()
  if (text.includes('rule_based') || text.includes('rule-based') || text.includes('deterministic')) return '规则分析 · 非大模型生成'
  return '分析模式未核实 · 详见来源'
}

export function fallbackLabel(analysis: Analysis): string {
  if (analysis.provenance.mode !== 'RULE_FALLBACK_MODE') return ''
  const reasons: Record<string, string> = {
    missing_configuration: '模型配置不完整', missing_api_key: '未配置模型密钥',
    model_timeout: '模型请求超时', model_unavailable: '模型服务不可用',
    invalid_response: '模型响应未通过校验', model_error: '模型调用未完成',
    not_configured: '模型尚未配置',
  }
  const reason = String(analysis.provenance.fallback_reason).toLowerCase()
  return `${reasons[reason] ?? (reason === 'model_not_configured' ? '模型尚未配置' : '模型分析未完成')}，本报告使用现有规则完成；并非大模型分析结果。`
}

export function reportDatasets(analysis: Analysis) {
  return analysis.datasets?.length ? analysis.datasets.map((dataset, index) => ({ ...dataset, title: dataset.title || `查询结果 ${index + 1}` })) : [{ title: '查询结果', columns: analysis.columns, rows: analysis.rows }]
}

export function reportInferences(analysis: Analysis): string[] {
  return analysis.inferences?.length ? analysis.inferences : analysis.hypotheses ?? []
}

export function executionSteps(analysis: Analysis): { agent: string; status: string; detail: string }[] {
  const statuses: Record<string, string> = { completed: '已完成', failed: '失败', working: '执行中', skipped: '未执行' }
  return (analysis.steps ?? []).map(step => ({
    agent: String(step.agent ?? step.tool ?? '分析步骤'),
    status: statuses[String(step.status)] ?? '状态未核实',
    detail: typeof step.detail === 'string'
      ? step.detail
      : typeof step.tool === 'string'
        ? step.tool
        : typeof step.method === 'string'
          ? step.method
          : '',
  }))
}

export function reportMetrics(analysis: Analysis): Metric[] {
  return analysis.metrics ?? []
}

export function metricText(metric: Metric): string {
  const value = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(metric.value)
  if (metric.unit === '%') return `${value}%`
  if (metric.unit === 'CNY') return `¥${value}`
  return `${value}${metric.unit ? ` ${metric.unit}` : ''}`
}

export function agentTraces(analysis: Analysis): AgentTrace[] {
  if (analysis.agents?.length) return analysis.agents
  const fromProvenance = analysis.provenance.agents
  return agentList(fromProvenance)
}

export interface AuditEvent {
  id: string
  action: string
  resource_type: string
  resource_id: string
  metadata: Record<string, unknown>
  created_at: string
}

const AUDIT_LABELS: Record<string, string> = {
  'analysis.submit': '提交分析',
  'analysis.complete': '分析完成',
  'analysis.failed': '分析失败',
  'user.create': '创建用户',
  'user.update': '更新用户',
  'user.role_change': '调整用户角色',
  'role.create': '创建角色',
  'role.update': '更新角色',
}

export function auditActionLabel(action: string): string {
  return AUDIT_LABELS[action] ?? action
}

export function auditMetaSummary(metadata: Record<string, unknown>): string {
  const parts: string[] = []
  if (typeof metadata.mode === 'string' && metadata.mode) parts.push(metadata.mode.replace('MULTI_AGENT_', '多Agent '))
  if (typeof metadata.agents === 'number') parts.push(`${metadata.agents} 个 Agent`)
  if (typeof metadata.error_code === 'string' && metadata.error_code) parts.push(`错误 ${metadata.error_code}`)
  if (typeof metadata.question_chars === 'number') parts.push(`${metadata.question_chars} 字`)
  return parts.join(' · ')
}

export function auditTime(value: string): string {
  const date = new Date(value.endsWith('Z') || value.includes('+') ? value : `${value}Z`)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  }).format(date)
}

export function followupLabel(analysis: Analysis): string {
  const followup = analysis.provenance.followup
  if (!followup || typeof followup !== 'object') return ''
  const record = followup as Record<string, unknown>
  if (record.used_history !== true) return ''
  const reports = typeof record.reports === 'number' ? record.reports : 1
  return `承接上文 ${reports} 轮`
}

export function orchestratorSummary(analysis: Analysis): string {
  const orchestrator = analysis.provenance.orchestrator
  if (!orchestrator || typeof orchestrator !== 'object') return ''
  const record = orchestrator as Record<string, unknown>
  const planner = record.planner === 'LLM_PLANNER' ? '模型规划' : record.planner === 'RULE_PLANNER' ? '规则规划' : ''
  const synthesis = record.synthesis === 'LLM' ? '模型汇总' : record.synthesis === 'DETERMINISTIC' ? '确定性汇总' : ''
  const selected = Array.isArray(record.selected_agents) ? record.selected_agents.length : 0
  return [planner, synthesis, selected ? `选中 ${selected} 个 Agent` : ''].filter(Boolean).join(' · ')
}

export function reportFromMessage(message: Message): Report | null {
  const nested = message.content.report
  if (nested && typeof nested === 'object') {
    const report = nested as Record<string, unknown>
    const analysis = analysisFrom(report.content)
    if (analysis) return { id: String(report.id ?? message.id), title: String(report.title ?? '经营分析报告'), status: String(report.status ?? 'completed'), content: analysis }
  }
  const analysis = analysisFrom(message.content.result) ?? analysisFrom(message.content.analysis) ?? analysisFrom(message.content)
  if (!analysis) return null
  return { id: String(message.content.report_id ?? message.id), title: '经营分析报告', status: 'completed', content: analysis }
}

export function formatCell(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'number') return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 4 }).format(value)
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}
