import { useEffect } from 'react'

// 显示组件:瞬态通知栈(限流/镜像错/操作失败等),自动消失 + 可手动关。纯展示,数据/回调经 props。
// 落点:输入框上方固定区(由 Composer 顶部挂载)—— 状态≠正文,不进会滚走的对话气泡。
export default function Toast({ toasts = [], onClose }) {
  if (toasts.length === 0) return null
  return (
    <div className="toast-stack">
      {toasts.map((t) => <ToastItem key={t.id} t={t} onClose={onClose} />)}
    </div>
  )
}

function ToastItem({ t, onClose }) {
  useEffect(() => {
    const ms = t.level === 'err' ? 8000 : t.level === 'warn' ? 6000 : 4000
    const timer = setTimeout(() => onClose(t.id), ms)
    return () => clearTimeout(timer)
  }, [t.id, t.n])   // 合并计数变化时续命定时器(风暴持续 → 单条常驻计数;停了才消失)
  return (
    <div className={'toast ' + (t.level || 'info')}>
      <span className="toast-text">{t.text}{t.n > 1 ? ` ×${t.n}` : ''}</span>
      <button className="toast-x" title="关闭" onClick={() => onClose(t.id)}>×</button>
    </div>
  )
}
