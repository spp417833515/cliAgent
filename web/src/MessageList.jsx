import { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { HOOK_LABEL } from './spec.js'
import { streamVerb, fmtElapsed } from './status.js'

// 显示组件:消息列表(空态 + 加载更早 + 气泡)。纯展示,数据/回调经 props,不持业务逻辑。
export default function MessageList({ messages, visibleCount, onLoadEarlier, cwd, now = 0 }) {
  const start = Math.max(0, messages.length - visibleCount)   // 只渲染最近 N 条
  return (
    <>
      {messages.length === 0 && (
        <div className="empty">
          <p>会话已就绪,工作目录:<code>{cwd || '(默认)'}</code></p>
          <p className="hint">输入消息开始;Agent 的文件/命令工具都在该目录内执行。</p>
        </div>
      )}
      {messages.length > visibleCount && (
        <button className="load-earlier" onClick={onLoadEarlier}>
          ↑ 加载更早(还有 {messages.length - visibleCount} 条)
        </button>
      )}
      {messages.slice(start).map((m, i) => <Bubble key={start + i} m={m} now={now} />)}
    </>
  )
}

function safeJson(v) {
  try {
    return JSON.stringify(v, null, 2)
  } catch {
    return String(v)
  }
}

// 气泡内流式占位:content&thinking 皆空且 streaming 时显"● 动词… 用时"(替代裸 ▋),让长静默窗口看得出在跑(R-V/V1)。
function StreamPlaceholder({ verb, elapsedMs }) {
  return <span className="stream-ph">● {verb}… {fmtElapsed(elapsedMs)}</span>
}

function Bubble({ m, now = 0 }) {
  const isUser = m.role === 'user'
  const [openTool, setOpenTool] = useState(null)   // 当前展开详情的工具下标(chips 紧凑渲染)
  const [copied, setCopied] = useState(false)
  const toolRef = useRef(null)
  // 工具结果详情:点详情外部任意处自动关闭(信息展示类 → 点空白即收)
  useEffect(() => {
    if (openTool == null) return
    const onDoc = (e) => { if (toolRef.current && !toolRef.current.contains(e.target)) setOpenTool(null) }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [openTool])
  function doCopy() {
    try { navigator.clipboard.writeText(m.content || '') } catch { /* 不支持剪贴板时静默 */ }
    setCopied(true); setTimeout(() => setCopied(false), 1500)
  }
  // 主气泡只显示主 Agent 自己的工具:排除 Agent/Task 启动(子代理在输入框下方 dock,由 task 事件驱动)。
  // 服务器侧工具(web_search/web_fetch 等)是主 Agent 的工具,正常显示。
  const mainTools = (m.tools || []).filter((t) => !/^(Agent|Task)$/.test(t.name || ''))
  return (
    <div className={'row ' + (isUser ? 'user' : 'assistant')}>
      <div className="avatar">{isUser ? '我' : 'AI'}</div>
      <div className="bubble">
        {m.thinking && (
          <details className="thinking">
            <summary>💭 思考</summary>
            <div className="think-body">{m.thinking}</div>
          </details>
        )}
        {mainTools.length > 0 && (
          <div className="toolstrip" ref={toolRef}>
            <div className="tool-chips">
              {mainTools.map((t, j) => {
                const st = t.is_error === true ? 'err' : t.result != null ? 'ok' : 'run'
                const mark = st === 'ok' ? '✓' : st === 'err' ? '✗' : '…'
                return (
                  <button
                    className={'toolchip-mini ' + st + (openTool === j ? ' open' : '')}
                    key={j}
                    onClick={() => setOpenTool(openTool === j ? null : j)}
                    title={t.name}
                  >
                    🔧 {t.name} <span className="tc-mark">{mark}</span>
                  </button>
                )
              })}
            </div>
            {openTool != null && mainTools[openTool] && (
              <div className="tool-pop">
                <button className="tool-pop-x" title="关闭" onClick={() => setOpenTool(null)}>×</button>
                <ToolDetail t={mainTools[openTool]} />
              </div>
            )}
          </div>
        )}
        {m.hookLog && m.hookLog.length > 0 && (
          <div className="hooks-fired">
            {m.hookLog.map((h, j) => (
              <div className={'hookfire ' + (h.action === 'block' ? 'blk' : '')} key={j}>
                🪝 {h.action}{h.tool ? ' · ' + h.tool : ''}
                {' · '}<strong>{HOOK_LABEL[h.action] || '已触发'}</strong>
                {h.detail ? ' · ' + h.detail : ''}
              </div>
            ))}
          </div>
        )}
        {isUser ? (
          <div className="content plain">{m.content}</div>
        ) : (
          <div className="content md">
            {m.content
              ? <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
              : (m.streaming && !m.thinking && <StreamPlaceholder verb={streamVerb(m)} elapsedMs={now - (m.startedAt || now)} />)}
            {m.content && m.streaming && <span className="cursor">▋</span>}
          </div>
        )}
        {m.error && <div className="err">⚠ {m.error}</div>}
        {(m.content || '').trim() && !m.streaming && (
          <button className="copy-corner" title="复制全部内容" onClick={doCopy}>{copied ? '✓ 已复制' : '📋 复制'}</button>
        )}
      </div>
    </div>
  )
}

// 工具详情(从 chips 点开):头部 + diff 预览 + 入参 + 结果。
function ToolDetail({ t }) {
  const diff = fileDiff(t)
  return (
    <div className="tool-detail">
      <div className="tool-head">
        🔧 {t.name}{diff ? ' · ' + diff.file : ''}
        {t.is_error === true ? ' · ✗ 失败' : t.result != null ? ' · ✓' : ''}
      </div>
      {diff && <DiffView diff={diff} />}
      {t.input && Object.keys(t.input).length > 0 && (
        <details className="tool-det" open>
          <summary>入参</summary>
          <pre>{safeJson(t.input)}</pre>
        </details>
      )}
      {t.result != null && t.result !== '' && (
        <details className="tool-det" open>
          <summary>结果{t.is_error ? '(错误)' : ''}</summary>
          <pre>{t.result}</pre>
        </details>
      )}
    </div>
  )
}

// Edit/Write/MultiEdit 入参 → 拟变更预览(纯前端,仅据工具**入参**算,不是磁盘真 diff:
// Write 无旧内容、Edit 可能失败/部分应用、Bash/外部工具的改动也不在此 —— 故标注为"拟变更预览"。
function fileDiff(t) {
  const inp = t.input || {}
  const name = t.name || ''
  const file = shortPath(inp.file_path || inp.path || inp.notebook_path || '')
  if (name === 'Write' && typeof inp.content === 'string') {
    return { file, hunks: [{ add: inp.content.split('\n') }] }
  }
  if (name === 'Edit' && typeof inp.old_string === 'string') {
    return { file, hunks: [{ del: inp.old_string.split('\n'), add: (inp.new_string || '').split('\n') }] }
  }
  if (name === 'MultiEdit' && Array.isArray(inp.edits)) {
    return { file, hunks: inp.edits.map((e) => ({ del: (e.old_string || '').split('\n'), add: (e.new_string || '').split('\n') })) }
  }
  return null
}

function DiffView({ diff }) {
  return (
    <details className="tool-det diff-det">
      <summary>拟变更预览(据工具入参,非磁盘真 diff)</summary>
      <pre className="diff">
        {diff.hunks.map((h, i) => (
          <span key={i}>
            {(h.del || []).map((l, k) => <span className="diff-del" key={'d' + k}>- {l}{'\n'}</span>)}
            {(h.add || []).map((l, k) => <span className="diff-add" key={'a' + k}>+ {l}{'\n'}</span>)}
          </span>
        ))}
      </pre>
    </details>
  )
}

function shortPath(p) {
  if (!p) return ''
  const parts = String(p).replace(/[\\/]+$/, '').split(/[\\/]/)
  return parts.length <= 2 ? p : '…/' + parts.slice(-2).join('/')
}
