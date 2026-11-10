import { describe, expect, it } from 'vitest'
import { agentTraces, analysisFrom, auditActionLabel, auditMetaSummary, auditTime, followupLabel, metricText, modelLabel, orchestratorSummary, reportMetrics } from '../src/presentation'

const base = { summary: '多 Agent 汇总', columns: ['paid_sales'], rows: [[100]], charts: [], findings: [], provenance: {} }

describe('多 Agent 报告展示契约', () => {
  it('多 Agent 模式标签不会被误标为单 Agent 或规则分析', () => {
    expect(modelLabel({ ...base, provenance: { mode: 'MULTI_AGENT_LLM_MODE', model_used: true } })).toContain('多 Agent')
    expect(modelLabel({ ...base, provenance: { mode: 'MULTI_AGENT_MIXED_MODE' } })).toContain('含规则降级')
    expect(modelLabel({ ...base, provenance: { mode: 'MULTI_AGENT_RULE_MODE' } })).toContain('多 Agent 规则模式')
  })

  it('指标、Agent 轨迹从持久化内容恢复且保持数值', () => {
    const metrics = [
      { key: 'paid_sales', label: '销售总额', value: 1985953.1, unit: 'CNY', definition: 'SUM' },
      { key: 'refund_amount_rate', label: '退款金额率', value: 5.53, unit: '%', definition: '退款/销售' },
    ]
    const agents = [{ key: 'sales', name: '销售分析 Agent', status: 'completed', mode: 'LLM_MODE', tool_calls: 3, rows: 11, elapsed_ms: 5700 }]
    const analysis = analysisFrom({ ...base, metrics, agents, provenance: { mode: 'MULTI_AGENT_LLM_MODE', orchestrator: { planner: 'LLM_PLANNER', synthesis: 'LLM', selected_agents: ['sales'] } } })!
    expect(reportMetrics(analysis)).toEqual(metrics)
    expect(agentTraces(analysis)[0]?.tool_calls).toBe(3)
    expect(orchestratorSummary(analysis)).toBe('模型规划 · 模型汇总 · 选中 1 个 Agent')
  })

  it('无结构指标时不会凭空生成指标或 Agent', () => {
    const analysis = analysisFrom({ ...base, metrics: [{ label: '缺失数值' }], agents: [{ name: 1 }] })!
    expect(reportMetrics(analysis)).toEqual([])
    expect(agentTraces(analysis)).toEqual([])
  })

  it('重试过的 Agent 保留 attempts 供界面提示', () => {
    const analysis = analysisFrom({ ...base, agents: [{ key: 'sales', name: '销售分析 Agent', status: 'completed', attempts: 2 }] })!
    expect(agentTraces(analysis)[0]?.attempts).toBe(2)
    const single = analysisFrom({ ...base, agents: [{ key: 'sales', name: '销售分析 Agent', status: 'completed' }] })!
    expect(agentTraces(single)[0]?.attempts).toBeUndefined()
  })

  it('失败 Agent 仍展示状态与错误码而不是隐藏', () => {
    const analysis = analysisFrom({ ...base, agents: [{ key: 'refund', name: '退款分析 Agent', status: 'failed', error_code: 'AGENT_TIMEOUT' }] })!
    expect(agentTraces(analysis)[0]).toMatchObject({ status: 'failed', error_code: 'AGENT_TIMEOUT' })
  })

  it('承接上文的报告显示轮次，独立提问不显示', () => {
    expect(followupLabel({ ...base, provenance: { followup: { used_history: true, reports: 2 } } })).toBe('承接上文 2 轮')
    expect(followupLabel({ ...base, provenance: { followup: { used_history: false, reports: 0 } } })).toBe('')
    expect(followupLabel({ ...base, provenance: {} })).toBe('')
    expect(followupLabel({ ...base, provenance: { followup: 'bad' } })).toBe('')
  })

  it('审计操作与元数据按中文展示，未知动作原样保留', () => {
    expect(auditActionLabel('analysis.complete')).toBe('分析完成')
    expect(auditActionLabel('analysis.failed')).toBe('分析失败')
    expect(auditActionLabel('custom.event')).toBe('custom.event')
    expect(auditMetaSummary({ mode: 'MULTI_AGENT_LLM_MODE', agents: 3 })).toBe('多Agent LLM_MODE · 3 个 Agent')
    expect(auditMetaSummary({ error_code: 'ANALYSIS_TIMEOUT' })).toBe('错误 ANALYSIS_TIMEOUT')
    expect(auditMetaSummary({})).toBe('')
  })

  it('审计时间按本地可读格式输出，非法值原样返回', () => {
    expect(auditTime('2026-11-06T06:24:02')).toContain('11/06')
    expect(auditTime('not-a-date')).toBe('not-a-date')
  })

  it('指标数值格式按单位区分', () => {
    expect(metricText({ key: 'a', label: 'a', value: 1234567.891, unit: 'CNY', definition: '' })).toBe('¥1,234,567.89')
    expect(metricText({ key: 'b', label: 'b', value: 5.5, unit: '%', definition: '' })).toBe('5.5%')
    expect(metricText({ key: 'c', label: 'c', value: 4334, unit: '笔', definition: '' })).toBe('4,334 笔')
  })
})
