import { describe, expect, it } from 'vitest'
import { analysisFrom, executionSteps, fallbackLabel, modelLabel, reportDatasets, reportInferences } from '../src/presentation'

const base = { summary: '模拟契约测试', columns: ['sales'], rows: [[123]], charts: [], findings: [], provenance: {} }

describe('模型与降级结果展示契约', () => {
  it('仅明确记录真实调用模型时展示LLM模式', () => {
    expect(modelLabel({ ...base, provenance: { mode: 'LLM_MODE', model_used: true } })).toContain('LLM_MODE')
    expect(modelLabel({ ...base, provenance: { mode: 'LLM_MODE', model_used: false } })).toBe('规则分析 · 非大模型生成')
    expect(modelLabel({ ...base, provenance: { provider: 'llm' } })).toContain('未核实')
  })
  it('降级明确告知而不回显未知异常详情', () => {
    const analysis = { ...base, provenance: { mode: 'RULE_FALLBACK_MODE', model_used: false, fallback_reason: 'secret-bearing-untrusted-error' } }
    expect(modelLabel(analysis)).toContain('RULE_FALLBACK_MODE')
    expect(fallbackLabel(analysis)).toContain('并非大模型')
    expect(fallbackLabel(analysis)).not.toContain('secret-bearing')
    expect(fallbackLabel({ ...base, provenance: { mode: 'RULE_FALLBACK_MODE', fallback_reason: 'MODEL_TIMEOUT' } })).toContain('超时')
  })
  it('旧持久化报告仍恢复原表格和规则标签', () => {
    const analysis = analysisFrom({ ...base, provenance: { model_mode: 'rule_based' } })!
    expect(reportDatasets(analysis)).toEqual([{ title: '查询结果', columns: ['sales'], rows: [[123]] }])
    expect(modelLabel(analysis)).toBe('规则分析 · 非大模型生成')
    expect(executionSteps(analysis)).toEqual([])
  })
  it('多数据集与事实、推断、限制恢复后不丢失', () => {
    const datasets = [{ title: '销售', columns: ['sales'], rows: [[123]] }, { title: '退款', columns: ['refund'], rows: [[5]] }]
    const analysis = analysisFrom({ ...base, datasets, facts: ['销售123'], inferences: ['可能受季节影响'], limitations: ['仅一个月'], steps: [{ agent: 'SQL', tool: 'execute_readonly_sql', status: 'failed' }] })!
    expect(reportDatasets(analysis)).toEqual(datasets)
    expect(analysis.limitations).toEqual(['仅一个月'])
    expect(analysis.inferences).toEqual(['可能受季节影响'])
    expect(executionSteps(analysis)[0]?.status).toBe('失败')
  })
  it('后端无标题数据集及hypotheses字段直接返回与历史恢复均兼容', () => {
    const analysis = { ...base, data_range: '最近六个月；当前只有30天数据', datasets: [{ columns: ['sales'], rows: [[123]] }], hypotheses: ['可能存在季节性'] }
    expect(reportDatasets(analysis)[0]?.title).toBe('查询结果 1')
    expect(reportInferences(analysis)).toEqual(['可能存在季节性'])
    expect(reportInferences(analysisFrom(analysis)!)).toEqual(['可能存在季节性'])
    expect(analysisFrom(analysis)?.datasets).toHaveLength(1)
    expect(analysisFrom(analysis)?.data_range).toBe(analysis.data_range)
  })
})
