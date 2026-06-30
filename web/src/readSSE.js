// SSE 帧解析(逻辑层 · 纯异步生成器):ReadableStream body → 逐个已解析事件对象。
// 单一信源(QUALITY-01):runTurn 与 subscribeLiveTail 共用,杜绝两份拆帧逻辑漂移。
// 坏帧 → console.warn 跳过(留证据,不静默、不中断整流);type==='done' → yield 后结束;
// abort/网络错 → 从 read() 抛出,交调用方 try/catch 各自兜底。
export async function* readSSE(body) {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true })
      let idx
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const frame = buf.slice(0, idx)
        buf = buf.slice(idx + 2)
        const line = frame.split('\n').find((l) => l.startsWith('data: '))
        if (!line) continue
        let ev
        try { ev = JSON.parse(line.slice(6)) } catch (e) { console.warn('[readSSE] 跳过坏帧:', e); continue }
        yield ev
        if (ev.type === 'done') return   // 语义结束即停(已 yield done,调用方可据此收敛)
      }
    }
  } finally {
    try { await reader.cancel() } catch { /* 收尾 */ }
  }
}
