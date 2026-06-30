import { describe, it, expect } from 'vitest'
import { replayToBubbles } from './replay.js'

// 构造 transcript 消息助手
const asst = (...blocks) => ({ role: 'assistant', blocks })
const user = (...blocks) => ({ role: 'user', blocks })
const text = (t) => ({ kind: 'text', text: t })
const tool = (id, name) => ({ kind: 'tool_use', id, name, input: {} })
const result = (id, t) => ({ kind: 'tool_result', tool_use_id: id, text: t, is_error: false })

describe('replayToBubbles — 连续工具合并 + 结果归并', () => {
  it('连续"纯工具"的 assistant 续作并入上一条 assistant 气泡(不再各自单独气泡)', () => {
    const msgs = [
      asst(text('我来改几个文件'), tool('a', 'Edit')),
      user(result('a', 'ok')),
      asst(tool('b', 'Edit')),       // 纯工具续作 → 合并
      user(result('b', 'ok')),
      asst(tool('c', 'Edit')),       // 纯工具续作 → 合并
      user(result('c', 'ok')),
      asst(text('改完了')),           // 有正文 → 新气泡
    ]
    const out = replayToBubbles(msgs)
    expect(out.length).toBe(2)                       // 不是 4 个独立气泡
    expect(out[0].tools.map((t) => t.id)).toEqual(['a', 'b', 'c'])  // 三个工具横向并入第一气泡
    expect(out[0].content).toBe('我来改几个文件')
    expect(out[1].content).toBe('改完了')
  })

  it('tool_result 按 id 归并到对应 tool_use(结果/错误填回)', () => {
    const out = replayToBubbles([asst(tool('x', 'Bash')), user(result('x', '命令输出'))])
    expect(out[0].tools[0].result).toBe('命令输出')
    expect(out[0].tools[0].is_error).toBe(false)
  })

  it('开头就是纯工具(无前序 assistant)→ 自成一气泡, 后续纯工具再并入它', () => {
    const out = replayToBubbles([asst(tool('a', 'Read')), user(result('a', 'r')), asst(tool('b', 'Read'))])
    expect(out.length).toBe(1)
    expect(out[0].tools.map((t) => t.id)).toEqual(['a', 'b'])
  })

  it('用户真消息打断 → 后面的工具不并到前一轮(分属不同轮)', () => {
    const out = replayToBubbles([
      asst(tool('a', 'Edit')),
      user(text('继续')),              // 真用户消息 → 独立气泡, 打断合并链
      asst(tool('b', 'Edit')),
    ])
    expect(out.length).toBe(3)         // [工具a] [用户:继续] [工具b]
    expect(out[1].role).toBe('user')
    expect(out[2].tools[0].id).toBe('b')
  })

  it('纯 tool_result 的 user 气泡被跳过(空内容不渲染)', () => {
    const out = replayToBubbles([user(result('a', 'x'))])
    expect(out.length).toBe(0)
  })
})
