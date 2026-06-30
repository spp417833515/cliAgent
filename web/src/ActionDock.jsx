import { useState } from 'react'

// 显示组件:输入框上方的【常驻待办区】——阻塞型交互(权限请求)+ 排队消息。
// 纯展示,数据/回调经 props,不持业务逻辑。落点脱离滚动正文 → 始终可见可点,不会滚走(铁律2)。
function safeJson(v) { try { return JSON.stringify(v, null, 2) } catch { return String(v) } }

export default function ActionDock({ perms = [], queue = [], bgRunning = false, onPerm, onAnswer, onEditQueued, onCancelQueued }) {
  if (perms.length === 0 && queue.length === 0 && !bgRunning) return null
  return (
    <div className="action-dock">
      {bgRunning && <div className="bg-running">⏳ 上一个回答在后台继续生成(刷新没中断它)· 完成后自动显示</div>}
      {perms.map((p) => (p.tool === 'AskUserQuestion'
        ? <QuestionCard key={p.request_id} p={p} onAnswer={onAnswer} />
        : <PermCard key={p.request_id} p={p} onPerm={onPerm} />))}
      {queue.length > 0 && (
        <div className="queue-list">
          <div className="queue-head">📥 排队中({queue.length})· 上一轮结束后自动发送</div>
          {queue.map((q, i) => (
            <div className="queue-item" key={q.id}>
              <span className="queue-text" title={q.text}>
                {q.text || (q.atts && q.atts.length ? '📎 ' + q.atts.map((a) => a.name).join(', ') : '(空)')}
              </span>
              <button className="queue-edit" title="取回输入框重新编辑" onClick={() => onEditQueued(i)}>✏ 编辑</button>
              <button className="queue-cancel" title="撤销这条" onClick={() => onCancelQueued(i)}>✕</button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// AskUserQuestion:模型带选项问用户(根治 B)。渲染 问题+选项;点选=答案回传给模型(非 allow/deny)。
// 单问题单选 → 点即提交(快路径);多问题 / 多选 → 收集后点「提交回答」一次合成回传(2.5)。
function QuestionCard({ p, onAnswer }) {
  const qs = (p.input && p.input.questions) || []
  const [sel, setSel] = useState({})   // { qi: [选中的 label] }
  const single = qs.length === 1 && !qs[0].multiSelect

  function toggle(qi, q, label) {
    setSel((s) => {
      const cur = s[qi] || []
      if (q.multiSelect) return { ...s, [qi]: cur.includes(label) ? cur.filter((l) => l !== label) : [...cur, label] }
      return { ...s, [qi]: [label] }   // 单选:替换
    })
  }
  function submit(immQi, immLabel) {
    const parts = qs.map((q, qi) => {
      const chosen = (immQi === qi) ? [immLabel] : (sel[qi] || [])
      return `「${q.question}」→ ${chosen.length ? chosen.join('、') : '(未选)'}`
    })
    onAnswer(p.request_id, '用户回答:' + parts.join(';'))
  }

  return (
    <div className="question-card">
      {qs.map((q, qi) => (
        <div className="q-block" key={qi}>
          <div className="q-text">❓ {q.header ? q.header + ' · ' : ''}{q.question}{q.multiSelect ? '(可多选)' : ''}</div>
          <div className="q-options">
            {(q.options || []).map((o, oi) => {
              const picked = (sel[qi] || []).includes(o.label)
              return (
                <button className={'q-option' + (picked ? ' picked' : '')} key={oi} title={o.description || ''}
                  onClick={single ? () => submit(qi, o.label) : () => toggle(qi, q, o.label)}>
                  {q.multiSelect ? (picked ? '☑ ' : '☐ ') : ''}{o.label}
                </button>
              )
            })}
          </div>
        </div>
      ))}
      {!single && <button className="q-submit" onClick={() => submit()}>提交回答</button>}
      {p.failed && <div className="perm-result err">⚠ {p.failed}</div>}
    </div>
  )
}

// 权限请求卡(从正文气泡迁出到此):允许 / 本会话 always / 拒绝。复用既有 .perm-card 样式。
function PermCard({ p, onPerm }) {
  return (
    <div className="perm-card">
      <div className="perm-head">⚠ Agent 请求权限:<strong>{p.tool}</strong></div>
      {p.input && Object.keys(p.input).length > 0 && (
        <details className="tool-det"><summary>入参</summary><pre>{safeJson(p.input)}</pre></details>
      )}
      {p.failed && <div className="perm-result err">⚠ {p.failed}</div>}
      <div className="perm-actions">
        <button className="perm-btn allow" onClick={() => onPerm(p.request_id, 'allow')}>允许</button>
        <button className="perm-btn always" onClick={() => onPerm(p.request_id, 'always')}>本会话 always</button>
        <button className="perm-btn deny" onClick={() => onPerm(p.request_id, 'deny')}>拒绝</button>
      </div>
    </div>
  )
}
