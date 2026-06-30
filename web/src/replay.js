// 逻辑层(纯函数):历史 transcript 消息 → 气泡模型。无 React,可单测。
// 关键:① tool_result 跨气泡按 id 归并到对应 tool_use;
//       ② 连续"纯工具"的 assistant 续作(无正文无思考)并入上一条 assistant 气泡的 chips
//          → 连续多个工具横向铺成一排(放不下换行),而非各自单独一个气泡。
export function replayToBubbles(msgs) {
  const list = msgs || []
  const resultById = {}
  for (const m of list)
    for (const b of m.blocks)
      if (b.kind === 'tool_result') resultById[b.tool_use_id] = { result: b.text, is_error: b.is_error }

  const out = []
  for (const m of list) {
    const content = m.blocks.filter((b) => b.kind === 'text').map((b) => b.text).join('\n\n')
    const thinking = m.blocks.filter((b) => b.kind === 'thinking').map((b) => b.text).join('\n\n')
    const tools = m.blocks
      .filter((b) => b.kind === 'tool_use')
      .map((b) => ({ id: b.id, name: b.name, input: b.input, ...(resultById[b.id] || {}) }))
    // 纯 tool_result 的 user 气泡(结果已并到 tool_use)→ 跳过
    if (!content.trim() && !thinking && tools.length === 0) continue
    // 合并:assistant 纯工具续作 → 并入上一条 assistant 气泡
    const last = out[out.length - 1]
    if (m.role === 'assistant' && !content.trim() && !thinking && tools.length > 0 && last && last.role === 'assistant') {
      last.tools = [...(last.tools || []), ...tools]
      continue
    }
    out.push({ role: m.role, content, thinking, tools, replay: true })
  }
  return out
}
