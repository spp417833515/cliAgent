import { describe, it, expect } from 'vitest'
import { fmtElapsed, fmtTokens, streamVerb } from './status.js'

describe('fmtElapsed — 用时紧凑串', () => {
  it('<60s 显 Ns', () => {
    expect(fmtElapsed(0)).toBe('0s')
    expect(fmtElapsed(5000)).toBe('5s')
    expect(fmtElapsed(59000)).toBe('59s')
  })
  it('>=60s 显 MmSs', () => {
    expect(fmtElapsed(60000)).toBe('1m0s')
    expect(fmtElapsed(62000)).toBe('1m2s')
    expect(fmtElapsed(302000)).toBe('5m2s')
  })
  it('负值/空兜底 0s(不臆造)', () => {
    expect(fmtElapsed(-100)).toBe('0s')
    expect(fmtElapsed(undefined)).toBe('0s')
  })
})

describe('fmtTokens — token 紧凑串', () => {
  it('<1000 原样', () => {
    expect(fmtTokens(0)).toBe('0')
    expect(fmtTokens(999)).toBe('999')
  })
  it('>=1000 显 X.Xk', () => {
    expect(fmtTokens(1234)).toBe('1.2k')
    expect(fmtTokens(11700)).toBe('11.7k')
  })
  it('空兜底 0', () => {
    expect(fmtTokens(undefined)).toBe('0')
  })
})

describe('streamVerb — 固定三态动词', () => {
  it('刚发出、还没任何输出 → 处理中(不再一发出就误显思考中)', () => {
    expect(streamVerb({ content: '', tools: [] })).toBe('处理中')
  })
  it('收到 thinking 内容 → 思考中', () => {
    expect(streamVerb({ content: '', thinking: '在想…', tools: [] })).toBe('思考中')
  })
  it('已出文本 → 生成中', () => {
    expect(streamVerb({ content: '正在回答', tools: [] })).toBe('生成中')
  })
  it('末尾工具运行中(无结果) → 调用工具中', () => {
    expect(streamVerb({ content: 'x', tools: [{ name: 'Read', result: null }] })).toBe('调用工具中')
  })
  it('工具已出结果后回到文本 → 生成中(不卡在工具态)', () => {
    expect(streamVerb({ content: 'x', tools: [{ name: 'Read', result: 'done' }] })).toBe('生成中')
  })
  it('/compact 压缩中(compacting 且无内容) → 压缩上下文中', () => {
    expect(streamVerb({ compacting: true, content: '', tools: [] })).toBe('压缩上下文中')
    expect(streamVerb({ compacting: true, content: '压缩完', tools: [] })).toBe('生成中')
  })
})
