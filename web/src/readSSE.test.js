import { describe, it, expect, vi } from 'vitest'
import { readSSE } from './readSSE.js'

// QUALITY-01 回归:SSE 拆帧抽成单一信源 readSSE。覆盖 runTurn(原无 try/catch,单坏帧中断整轮)
// 与 subscribeLiveTail(有 catch)两份逻辑的并集,杜绝再漂移。
function mockBody(chunks) {
  let i = 0
  return {
    getReader() {
      return {
        read: async () =>
          i < chunks.length
            ? { done: false, value: new TextEncoder().encode(chunks[i++]) }
            : { done: true, value: undefined },
        cancel: async () => {},
      }
    },
  }
}

async function collect(body) {
  const out = []
  for await (const ev of readSSE(body)) out.push(ev)
  return out
}

describe('readSSE(单一信源 SSE 拆帧)', () => {
  it('解析单帧', async () => {
    expect(await collect(mockBody(['data: {"type":"text_delta","text":"hi"}\n\n'])))
      .toEqual([{ type: 'text_delta', text: 'hi' }])
  })

  it('一个 chunk 内多帧', async () => {
    const evs = await collect(mockBody(['data: {"type":"a"}\n\ndata: {"type":"b"}\n\n']))
    expect(evs.map((e) => e.type)).toEqual(['a', 'b'])
  })

  it('跨 chunk 的帧边界正确重组', async () => {
    expect(await collect(mockBody(['data: {"type":"x"', '}\n\n']))).toEqual([{ type: 'x' }])
  })

  it('坏帧跳过且 warn(不静默、不中断整流)', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const evs = await collect(mockBody(['data: {bad json}\n\ndata: {"type":"ok"}\n\n']))
    expect(evs).toEqual([{ type: 'ok' }])      // 坏帧后仍继续(修 runTurn 单坏帧中断整轮的漂移)
    expect(warn).toHaveBeenCalled()
    warn.mockRestore()
  })

  it('done 事件后停止(yield done 但不再产出其后帧)', async () => {
    const evs = await collect(mockBody(['data: {"type":"a"}\n\ndata: {"type":"done"}\n\ndata: {"type":"after"}\n\n']))
    expect(evs.map((e) => e.type)).toEqual(['a', 'done'])
  })

  it('无 data: 行的帧(注释/空)跳过', async () => {
    expect(await collect(mockBody([': comment\n\ndata: {"type":"ok"}\n\n']))).toEqual([{ type: 'ok' }])
  })
})
