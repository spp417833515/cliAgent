import { describe, it, expect } from 'vitest'
import { patchById } from './messageOps.js'

// 回归:流式中途点🧠(往末尾插信息气泡)不再劫持流式更新。
// 旧 bug:patchLast 用 ms[length-1] → 插气泡后,正文/usage/turn_end 全打到信息气泡,
// 真流式气泡孤儿化(永远"处理中")。修复:patchById 按 _id 定位,与位置无关。
describe('messageOps.patchById(流式按身份定位,防中途插气泡劫持)', () => {
  it('插入信息气泡后,流式更新仍打到原流式消息,而非最后一条', () => {
    let msgs = [
      { role: 'user', content: 'hi' },
      { _id: 7, role: 'assistant', content: '', streaming: true },
    ]
    // 流式途中点🧠 → 旧实现会 pushInfo 一条信息气泡到末尾
    msgs = [...msgs, { role: 'assistant', content: '上下文明细…', local: true }]
    // 流式 delta 来了:按 id 定位
    msgs = patchById(msgs, 7, (m) => ({ ...m, content: m.content + '正文' }))
    msgs = patchById(msgs, 7, (m) => ({ ...m, streaming: false }))
    expect(msgs[1].content).toBe('正文')          // ✅ 正文进了真流式消息
    expect(msgs[1].streaming).toBe(false)          // ✅ 流式正常收尾(不再卡"处理中")
    expect(msgs[2].content).toBe('上下文明细…')    // ✅ 信息气泡没被污染
    expect(msgs[2].streaming).toBeUndefined()      // ✅ 信息气泡没被误标 streaming
  })

  it('对象补丁与函数补丁都支持', () => {
    const msgs = [{ _id: 1, content: 'a', tokensOut: 0 }]
    expect(patchById(msgs, 1, { tokensOut: 5 })[0].tokensOut).toBe(5)
    expect(patchById(msgs, 1, (m) => ({ ...m, content: m.content + 'b' }))[0].content).toBe('ab')
  })

  it('id 不存在 / 为 null → 原数组原样返回(换记忆清空后迟到帧不崩)', () => {
    const msgs = [{ _id: 1, content: 'a' }]
    expect(patchById(msgs, 999, (m) => ({ ...m, content: 'x' }))).toBe(msgs)
    expect(patchById(msgs, null, (m) => ({ ...m, content: 'x' }))).toBe(msgs)
    expect(patchById([], 1, (m) => m)).toEqual([])
  })

  // 回归:旧 bug "两条气泡都卡进行中"。机制 = 旧轮 finally 用【共享 streamIdRef.current】清,
  // 而它已被新轮覆盖 → 清错对象 → 旧气泡 streaming 永真(busy 却已解开,发了新消息)。
  // 修复:runTurn 用【本轮自己的 sid】闭包清(clearThisTurn),与共享 ref 当前指向无关。
  it('旧轮按自己的 sid 收尾:即便共享 streamIdRef 已被新轮覆盖,也只清旧气泡而非误清新轮', () => {
    const msgs = [
      { _id: 1, role: 'assistant', content: '选C…', streaming: true },  // 旧轮 A
      { _id: 2, role: 'assistant', content: '', streaming: true },       // 新轮 B(共享 ref 现指向它)
    ]
    // ❌ 旧实现:按共享 ref(=2)清 → 清的是 B,A 永远卡 streaming=true(正是 bug)
    const wrong = patchById(msgs, 2, (m) => ({ ...m, streaming: false }))
    expect(wrong[0].streaming).toBe(true)   // 旧实现下 A 仍卡
    expect(wrong[1].streaming).toBe(false)
    // ✅ 新实现:clearThisTurn 用本轮自己的 sid(A=1)清 → 必中 A,且不动 B
    const fixed = patchById(msgs, 1, (m) => ({ ...m, streaming: false }))
    expect(fixed[0].streaming).toBe(false)  // A 被正确收尾
    expect(fixed[1].streaming).toBe(true)   // B 不受影响
  })
})
