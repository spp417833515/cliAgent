// 消息列表纯操作(可单测)。核心:**按身份(_id)定位流式消息**,而非"最后一条"。
// 根因:patchLast 用 ms[length-1],一旦流式途中往末尾插了信息气泡(如点🧠的上下文明细),
// 后续流式 delta/usage/turn_end 就全打到那条信息气泡上,真流式气泡被孤儿化(永远"处理中")。
// 解法:流式气泡带稳定 _id,更新按 id 找,插任何气泡都劫持不了。

export function patchById(messages, id, patch) {
  if (id == null) return messages
  const i = messages.findIndex((m) => m._id === id)
  if (i < 0) return messages                       // 该消息已不在(清空/换记忆)→ 原样返回,不崩
  const next = messages.slice()
  next[i] = typeof patch === 'function' ? patch(next[i]) : { ...next[i], ...patch }
  return next
}
