import { useRef, useState } from 'react'

// 瞬态通知栈(单一信源):限流/镜像错/操作失败等 → 输入框上方浮现、自动消失,不进正文。
// 自带防风暴:同文同级合并计数(×N,不堆新条+新定时器);上限 maxSize,FIFO 丢最旧。
export function useToasts(maxSize = 50) {
  const [toasts, setToasts] = useState([])
  const seq = useRef(0)
  const pushToast = (text, level = 'info') => setToasts((ts) => {
    const last = ts[ts.length - 1]
    if (last && last.text === text && last.level === level) {
      return [...ts.slice(0, -1), { ...last, n: (last.n || 1) + 1 }]
    }
    const next = [...ts, { id: ++seq.current, text, level, n: 1 }]
    return next.length > maxSize ? next.slice(next.length - maxSize) : next
  })
  const dismissToast = (id) => setToasts((ts) => ts.filter((t) => t.id !== id))
  return { toasts, pushToast, dismissToast }
}
