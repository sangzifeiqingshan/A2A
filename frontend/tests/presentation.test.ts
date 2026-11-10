import { describe, expect, it } from 'vitest'
import { analysisFrom, formatCell, messageText, reportFromMessage } from '../src/presentation'
import type { Message } from '../src/types'

const content = { summary: '测试报告，不是真实查询证据', columns: ['category', 'sales'], rows: [['测试类别', 123]], charts: [], findings: ['测试发现'], provenance: { data_kind: 'synthetic_demo', model_mode: 'rule_based' } }

describe('报告和历史会话契约', () => {
  it('从持久化助手消息恢复嵌入报告', () => {
    const message: Message = { id: '9', role: 'assistant', created_at: '2026-01-01', content: { report: { id: '42', title: '品类销售', status: 'completed', content } } }
    const report = reportFromMessage(message)
    expect(report?.id).toBe('42')
    expect(report?.content.rows).toEqual([['测试类别', 123]])
    expect(report?.content.provenance.model_mode).toBe('rule_based')
  })

  it('只有报告ID时不伪造报告，交由页面请求真实报告', () => {
    expect(reportFromMessage({ id: '10', role: 'assistant', created_at: '', content: { report_id: '42' } })).toBeNull()
  })

  it('没有完整结果结构时不将普通消息当成已完成报告', () => {
    expect(analysisFrom({ summary: '执行失败' })).toBeNull()
    expect(messageText({ id: '1', role: 'user', content: { content: '销售额怎样？' }, created_at: '' })).toBe('销售额怎样？')
  })

  it('空数据单元格不会变成零值', () => {
    expect(formatCell(null)).toBe('—')
    expect(formatCell(0)).toBe('0')
  })
})
