import { useState } from 'react'

// 顶栏"运行终端"指示:跨项目运行中的会话(一会话=一 reclaude 进程=一终端)。
// 黄呼吸=在途 · 绿=结束未看;点开 popover 可一键跳转 / 停止(停止=真打断在途轮)。
export default function RunningBar({ items = [], onJump, onStop }) {
  const [open, setOpen] = useState(false)
  if (!items.length) return null
  const runningN = items.filter((i) => i.running).length
  const label = runningN > 0 ? `▶ ${runningN} 运行` : `● ${items.length} 待看`
  return (
    <div className="runbar-wrap">
      <button className="ghost runbar-btn" onClick={() => setOpen((v) => !v)} title="跨项目运行中的会话(终端)">{label}</button>
      {open && (
        <>
          <div className="proj-backdrop" onClick={() => setOpen(false)} />
          <div className="proj-menu runbar-menu">
            {items.map((it) => (
              <div className="run-row" key={it.id}>
                <span className={'dot ' + (it.running ? 'dot-yellow breathe' : 'dot-green')} title={it.running ? '对话进行中' : '有未查看的新回复'} />
                <button className="run-name" onClick={() => { onJump(it.cwd, it.id); setOpen(false) }} title={it.cwd}>
                  <span className="run-title">{it.title}</span>
                  <span className="run-proj sub">{it.projectName}</span>
                </button>
                {it.running && <button className="ghost danger run-stop" onClick={() => onStop(it.id, it.cwd)}>停止</button>}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
