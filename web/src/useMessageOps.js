import { patchById } from './messageOps.js'

// 消息就地改的单一信源(收口原 ChatView 散落的 patchLast/patchStreaming/clearThisTurn 三写法)。
// 三者本质都是 setMessages 的不同定位封装,调用方一行:
//   patchLast(patch)       改最后一条(控制类提示:改授权/模型失败、回退结果)
//   patchStreaming(patch)  按【当前在途流式 _id】改(不认"最后一条",防中途插气泡劫持)
//   patchTurn(sid, patch)  按【指定轮 sid】改(闭包绑定本轮,finally 必中本轮气泡,根治"旧气泡卡进行中")
export function useMessageOps(setMessages, streamIdRef) {
  const patchLast = (patch) => setMessages((ms) => {
    if (ms.length === 0) return ms
    const next = ms.slice()
    const i = next.length - 1
    next[i] = typeof patch === 'function' ? patch(next[i]) : { ...next[i], ...patch }
    return next
  })
  const patchStreaming = (patch) => setMessages((ms) => patchById(ms, streamIdRef.current, patch))
  const patchTurn = (sid, patch) => setMessages((ms) => patchById(ms, sid, patch))
  return { patchLast, patchStreaming, patchTurn }
}
