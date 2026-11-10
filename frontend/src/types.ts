export interface Session {
  id: string
  title: string
  created_at: string
  expires_at: string
  report_count?: number
  last_active_at?: string | null
}

export interface ChartSpec {
  type: 'bar' | 'line'
  title: string
  x: string[]
  series: { name: string; data: number[] }[]
}

export interface Metric {
  key: string
  label: string
  value: number
  unit: string
  definition: string
}

export interface MetricIssue {
  code: string
  message: string
  metrics?: string[]
}

export interface EvidenceRef {
  evidence_id: string
  agent: string
  agent_name: string
  title: string
  period: string
  columns: string[]
  row_count: number
}

export interface AgentTrace {
  key: string
  name: string
  status: string
  mode?: string
  url?: string
  model_calls?: number
  tool_calls?: number
  rows?: number
  elapsed_ms?: number
  task?: string
  reason?: string
  error_code?: string | null
  attempts?: number
  stage?: string
  correlation_id?: string
}

export interface Analysis {
  summary: string
  columns: string[]
  rows: unknown[][]
  charts: ChartSpec[]
  findings: string[]
  provenance: Record<string, unknown>
  steps?: Record<string, unknown>[]
  datasets?: { title?: string; columns: string[]; rows: unknown[][] }[]
  facts?: string[]
  inferences?: string[]
  hypotheses?: string[]
  data_range?: string
  limitations?: string[]
  metrics?: Metric[]
  agents?: AgentTrace[]
  execution_status?: 'completed' | 'partial' | 'failed'
  recommendations?: string[]
  metric_issues?: MetricIssue[]
  evidence?: EvidenceRef[]
}

export interface Report {
  id: string
  title: string
  status: string
  content: Analysis
}

export interface Message {
  id: string
  role: string
  content: Record<string, unknown>
  created_at: string
}

export interface TaskResult {
  task_id: string
  session_id: string
  status: string
  report: Report | null
  error_code: string | null
  steps?: Record<string, unknown>[]
  progress?: { stage?: string; step_count?: number; finished_steps?: number; updated_at?: string | null }
}
