// 逻辑层(纯函数):流式状态行的格式化与动词推导。无 React、无副作用,参数进→结果出,便于单测。
// 状态行口径(05 决策 #1/#2/#3):`✻ 动词…(用时 · ↓输出 ↑输入)`,token 只读显示后端 usage,不前端累加。

// 用时:毫秒 → 紧凑串。<60s 显 "Ns";否则 "MmSs"。
export function fmtElapsed(ms) {
  const s = Math.max(0, Math.floor((ms || 0) / 1000))
  if (s < 60) return s + 's'
  return Math.floor(s / 60) + 'm' + (s % 60) + 's'
}

// token:数值 → 紧凑串。<1000 原样;否则 "X.Xk"。
export function fmtTokens(n) {
  const v = n || 0
  return v < 1000 ? String(v) : (v / 1000).toFixed(1) + 'k'
}

// 动词:运行中工具→调用工具中;已出文本→生成中;有思考内容→思考中;否则(刚发出、还没任何输出)→ 处理中。
// 注:只有真收到 thinking 增量(m.thinking 非空)才显"思考中",不再一发出就误显思考中。
export function streamVerb(m) {
  if (m.compacting && !(m.content && m.content.length)) return '压缩上下文中'
  const tools = m.tools || []
  const last = tools[tools.length - 1]
  if (last && last.result == null && last.is_error == null) return '调用工具中'
  if (m.content && m.content.length) return '生成中'
  if (m.thinking && m.thinking.length) return '思考中'
  return '处理中'
}
