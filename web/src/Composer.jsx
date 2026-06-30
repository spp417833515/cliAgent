import { useEffect, useRef, useState } from 'react'
import { api } from './api.js'
import { CLIENT_CMD_LIST } from './clientCommands.js'
import { MODEL_LABEL } from './labels.js'
import RunStatusDock from './RunStatusDock.jsx'
import ActionDock from './ActionDock.jsx'
import Toast from './Toast.jsx'

// 输入框组件(对话组件的"输入"侧):自持输入态(文本/附件/斜杠菜单/@文件菜单/拖拽/上传),
// 只通过回调与业务层(ChatView)通信:onSend(text, attachments) / onStop / 内联胶囊 onSet*。
// 不碰 messages / 不跑流式 / 不做语义分类——那些是业务层编排。RunStatusDock(运行状态显示)挂在这里。
export default function Composer({
  session, cwd, busy, stopping, ctxTokens, sessionCost = 0, lastTurnCost = null, running = null, now = 0,
  checkpoints = [], usageTurns = [], onRewind, shells = [], subagents = [],
  mcpServers = [], ctxUsage = null, commands = [], catalog = {}, providers = [],
  onSend, onStop, onStopTask, onCtxClick, onLoadMcp, onReconnectMcp, onToggleMcp,
  onSetProvider, onSetPerm, onSetEffort, onSetModel, onManageProviders,
  perms = [], queue = [], toasts = [], editDraft = null, bgRunning = false,
  onPerm, onAnswer, onEnqueue, onEditQueued, onCancelQueued, onDismissToast,
}) {
  const [input, setInput] = useState('')
  const [attachments, setAttachments] = useState([])
  const [dragging, setDragging] = useState(false)
  const [uploadErr, setUploadErr] = useState('')
  const [cmdIdx, setCmdIdx] = useState(0)
  const [cmdDismissed, setCmdDismissed] = useState(false)
  const [fileMatches, setFileMatches] = useState([])
  const [fileIdx, setFileIdx] = useState(0)
  const [atDismissed, setAtDismissed] = useState(false)
  const fileRef = useRef(null)
  const taRef = useRef(null)
  // 2.3 输入框自适应高度:先归 auto 再按 scrollHeight 设(才能随删减回缩),上限 160px(与 CSS 一致)。
  function autoGrow() {
    const el = taRef.current
    if (!el) return
    el.style.height = 'auto'
    const need = el.scrollHeight + 2                       // +2:补 border-box 上下 1px border(否则内容溢出 2px → 恒显滚动条)
    el.style.height = Math.min(need, 160) + 'px'
    el.style.overflowY = need > 160 ? 'auto' : 'hidden'    // 未超上限 → 无滚动条;超 160 才可滚
  }
  useEffect(() => { autoGrow() }, [input])
  // W3/L5:草稿持久化 —— 已打未发的文本存 localStorage,刷新/换会话不丢(非侵入,替代 beforeunload 警告)。
  const draftKey = 'cliagent:draft:' + (session?.id || '')
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { const d = localStorage.getItem(draftKey); if (d) setInput(d) }, [draftKey])
  useEffect(() => { if (input) localStorage.setItem(draftKey, input); else localStorage.removeItem(draftKey) }, [input, draftKey])

  // 斜杠命令补全:输入是 "/xxx"(还没空格)时, 按前缀过滤命令清单
  const slashMatch = /^\/(\S*)$/.exec(input)
  const cmdMatches = slashMatch
    ? [...CLIENT_CMD_LIST, ...(commands || [])]
        .filter((c) => (c.name || '').toLowerCase().startsWith(slashMatch[1].toLowerCase()))
        .slice(0, 8)
    : []
  const showCmdMenu = cmdMatches.length > 0 && !cmdDismissed

  // @ 文件引用补全:输入末尾 "@query"(@ 在行首或空格后)→ 项目内文件模糊搜
  const atMatch = /(?:^|\s)@([^\s@]*)$/.exec(input)
  const atQuery = atMatch ? atMatch[1] : null
  useEffect(() => {
    if (atQuery == null || atDismissed) { setFileMatches([]); return }
    let cancelled = false
    const id = setTimeout(() => {
      api.fileSearch(cwd, atQuery)
        .then((d) => { if (!cancelled) setFileMatches((d.files || []).slice(0, 8)) })
        .catch(() => { if (!cancelled) setFileMatches([]) })
    }, 150)
    return () => { cancelled = true; clearTimeout(id) }
  }, [atQuery, atDismissed, cwd])
  const showFileMenu = fileMatches.length > 0 && atQuery != null && !atDismissed
  function chooseFile(path) {
    const at = input.lastIndexOf('@')
    if (at < 0) return
    setInput(input.slice(0, at) + '@' + path + ' ')
    setAtDismissed(true); setFileMatches([])
  }

  // C-4 模型下拉:选了提供商且其有模型全名列表 → 列全名;否则回落内置别名
  const selProvider = (providers || []).find((p) => p.id === (session.spec?.provider_id || ''))
  const modelOptions = (selProvider && (selProvider.models || []).length)
    ? [{ value: '', label: '默认' }].concat(selProvider.models.map((m) => ({ value: m, label: m })))
    : [{ value: '', label: '默认' }].concat((catalog.models || ['opus', 'sonnet', 'haiku']).map((mo) => ({ value: mo, label: MODEL_LABEL[mo] || mo })))

  // 发送:清掉输入/附件,把 (text, attachments) 交给业务层(命令分类 / 流式都在 ChatView)
  function doSend(override) {
    const text = (override !== undefined ? override : input).trim()
    if (!text && attachments.length === 0) return
    const atts = attachments
    setInput(''); setAttachments([]); setCmdDismissed(true); setAtDismissed(true)
    if (busy) { onEnqueue(text, atts); return }   // 忙时入队(有反馈、可撤销/重编辑),不再静默丢
    onSend(text, atts)
  }
  // 取回编辑:ChatView 把排队消息送回输入框(按 _k 触发一次)
  useEffect(() => {
    if (editDraft && editDraft.text != null) { setInput(editDraft.text); setAttachments(editDraft.atts || []) }
  }, [editDraft && editDraft._k])
  function completeCmd(c) {
    if (c.client) { doSend('/' + c.name); return }   // 本地命令无参 → 直接发(ChatView 分类后本地处理)
    setInput('/' + c.name + ' '); setCmdDismissed(true)
  }
  function chooseCmd(c) {
    if (!c) return
    if (c.client) { doSend('/' + c.name); return }
    if (c.argumentHint) { completeCmd(c); return }   // 需参 → 补全到输入框, 不直接发
    doSend('/' + c.name)
  }

  function onComposerKey(e) {
    if (showFileMenu) {
      if (e.key === 'ArrowDown') { e.preventDefault(); setFileIdx((i) => Math.min(i + 1, fileMatches.length - 1)); return }
      if (e.key === 'ArrowUp') { e.preventDefault(); setFileIdx((i) => Math.max(i - 1, 0)); return }
      if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); chooseFile(fileMatches[fileIdx] || fileMatches[0]); return }
      if (e.key === 'Escape') { e.preventDefault(); setAtDismissed(true); return }
    }
    if (showCmdMenu) {
      if (e.key === 'ArrowDown') { e.preventDefault(); setCmdIdx((i) => Math.min(i + 1, cmdMatches.length - 1)); return }
      if (e.key === 'ArrowUp') { e.preventDefault(); setCmdIdx((i) => Math.max(i - 1, 0)); return }
      if (e.key === 'Enter') { e.preventDefault(); chooseCmd(cmdMatches[cmdIdx] || cmdMatches[0]); return }
      if (e.key === 'Tab') { e.preventDefault(); completeCmd(cmdMatches[cmdIdx] || cmdMatches[0]); return }
      if (e.key === 'Escape') { e.preventDefault(); setCmdDismissed(true); return }
    }
    if (e.key === 'Escape' && busy) { e.preventDefault(); onStop(); return }
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); doSend() }
  }

  // 上传图片/文件 → 附件(发送时让 Agent 用 Read 看)。错误进独立 banner。
  async function uploadFiles(files) {
    setUploadErr('')
    for (const f of Array.from(files || [])) {
      const fname = (f.name && f.name.trim()) ? f.name : ('pasted-' + Date.now() + '.' + ((f.type && f.type.split('/')[1]) || 'png'))
      try {
        const data = await new Promise((res, rej) => {
          const r = new FileReader()
          r.onload = () => res(r.result)
          r.onerror = rej
          r.readAsDataURL(f)
        })
        const r = await api.upload(cwd, fname, data)
        setAttachments((a) => [...a, { path: r.path, name: r.name }])
      } catch (e) {
        setUploadErr(`上传「${fname}」失败:` + String(e.message || e))
      }
    }
  }
  function onPaste(e) {
    const items = e.clipboardData?.items || []
    const imgs = []
    for (const it of items) {
      if (it.kind === 'file' && (it.type || '').startsWith('image/')) {
        const f = it.getAsFile()
        if (f) imgs.push(f)
      }
    }
    if (imgs.length) { e.preventDefault(); uploadFiles(imgs) }
  }

  return (
    <footer
      className="composer"
      onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false) }}
      onDrop={(e) => { e.preventDefault(); setDragging(false); if (e.dataTransfer.files?.length) uploadFiles(e.dataTransfer.files) }}
    >
      {/* 输入框上方固定区:瞬态通知 + 待办(权限/排队消息)—— 始终可见可点,不进滚动正文 */}
      <Toast toasts={toasts} onClose={onDismissToast} />
      <ActionDock perms={perms} queue={queue} bgRunning={bgRunning} onPerm={onPerm} onAnswer={onAnswer} onEditQueued={onEditQueued} onCancelQueued={onCancelQueued} />
      {showFileMenu && (
        <div className="cmd-menu file-menu">
          {fileMatches.map((f, i) => (
            <div
              className={'cmd-item ' + (i === fileIdx ? 'active' : '')}
              key={f}
              onMouseEnter={() => setFileIdx(i)}
              onMouseDown={(e) => { e.preventDefault(); chooseFile(f) }}
            >
              <span className="cmd-name">📄 {f.split('/').pop()}</span>
              <span className="cmd-desc">{f}</span>
            </div>
          ))}
        </div>
      )}
      {showCmdMenu && (
        <div className="cmd-menu">
          {cmdMatches.map((c, i) => (
            <div
              className={'cmd-item ' + (i === cmdIdx ? 'active' : '')}
              key={c.name}
              onMouseEnter={() => setCmdIdx(i)}
              onMouseDown={(e) => { e.preventDefault(); chooseCmd(c) }}
            >
              <span className="cmd-name">/{c.name}</span>
              {c.argumentHint && <span className="cmd-hint">{c.argumentHint}</span>}
              {c.description && <span className="cmd-desc">{c.description}</span>}
            </div>
          ))}
        </div>
      )}
      {attachments.length > 0 && (
        <div className="att-chips">
          {attachments.map((a, i) => (
            <span className="att-chip" key={a.path} title={a.path}>
              📎 {a.name}
              <button className="att-x" onClick={() => setAttachments((arr) => arr.filter((_, j) => j !== i))}>×</button>
            </span>
          ))}
        </div>
      )}
      {uploadErr && <div className="upload-err">⚠ {uploadErr} <button className="upload-err-x" onClick={() => setUploadErr('')}>×</button></div>}
      {dragging && <div className="att-drop-hint">松开以添加附件(图片/文件)</div>}
      <input
        type="file"
        ref={fileRef}
        multiple
        style={{ display: 'none' }}
        onChange={(e) => { if (e.target.files?.length) uploadFiles(e.target.files); e.target.value = '' }}
      />
      <div className="composer-input-row">
        <textarea
          ref={taRef}
          value={input}
          onChange={(e) => { setInput(e.target.value); setCmdDismissed(false); setCmdIdx(0); setAtDismissed(false); setFileIdx(0) }}
          onKeyDown={onComposerKey}
          onPaste={onPaste}
          placeholder="输入消息,/ 唤出命令,@ 引用项目文件,Enter 发送,Esc 停止,Shift+Enter 换行;可拖拽 / 粘贴图片"
          rows={1}
        />
        {busy ? (
          <button className="send stop" onClick={onStop} disabled={stopping} title="停止当前响应 (Esc)">
            {stopping ? '停止中…' : '⏹ 停止'}
          </button>
        ) : (
          <button className="send" onClick={() => doSend()} disabled={!input.trim() && attachments.length === 0}>发送</button>
        )}
      </div>
      <div className="composer-bar">
        <button type="button" className="pill att-add" title="添加附件(图片/文件)" onClick={() => fileRef.current?.click()}>＋</button>
        <PillSelect
          prefix="渠道: "
          value={session.spec?.provider_id || ''}
          missingLabel="⚠ 渠道缺失"
          onChange={(v) => (v === '__manage__' ? onManageProviders() : onSetProvider(v))}
          title="提供商(切换=重建会话;reclaude=内置零配)"
          options={[{ value: '', label: 'reclaude' }]
            .concat((providers || []).map((p) => ({ value: p.id, label: p.name })))
            .concat([{ value: '__manage__', label: '⚙ 管理提供商…' }])}
        />
        <PillSelect
          value={session.spec?.permission_mode || 'default'}
          danger={(session.spec?.permission_mode || 'default') === 'bypassPermissions'}
          onChange={onSetPerm}
          title="授权模式(热切,不重启)"
          options={(catalog.permission_modes || ['default', 'acceptEdits', 'plan', 'bypassPermissions']).map((m) => (
            { value: m, label: (m === 'bypassPermissions' ? '⚠ ' : '') + ({ bypassPermissions: 'Full access', acceptEdits: '接受编辑', plan: '计划', default: '默认' }[m] || m) }
          ))}
        />
        <PillSelect
          prefix="思考: "
          value={session.spec?.effort || ''}
          onChange={onSetEffort}
          title="思考力度(下一轮起生效)"
          options={[{ value: '', label: '默认' }].concat(
            (catalog.effort_levels || ['low', 'medium', 'high', 'xhigh', 'max']).map((lv) => ({ value: lv, label: ({ low: '低', medium: '中', high: '高', xhigh: '超高', max: '最大' }[lv] || lv) })),
          )}
        />
        <PillSelect
          prefix="模型: "
          value={session.spec?.model || ''}
          onChange={onSetModel}
          title="模型(热切,下一轮起生效)"
          options={modelOptions}
        />
        {/* 运行状态(上下文/子代理/shell/MCP)与 pills 同一行,自带 rs-spacer 靠右 */}
        <RunStatusDock
          ctxTokens={ctxTokens}
          sessionCost={sessionCost}
          lastTurnCost={lastTurnCost}
          running={running}
          now={now}
          checkpoints={checkpoints}
          usageTurns={usageTurns}
          onRewind={onRewind}
          shells={shells}
          subagents={subagents}
          mcpServers={mcpServers}
          ctxUsage={ctxUsage}
          onStopTask={onStopTask}
          onCtxClick={onCtxClick}
          onLoadMcp={onLoadMcp}
          onReconnectMcp={onReconnectMcp}
          onToggleMcp={onToggleMcp}
        />
      </div>
    </footer>
  )
}

// 胶囊按钮 + 弹出菜单(替代原生 select,更精致;菜单向上弹)
function PillSelect({ value, options, onChange, danger, prefix = '', title, missingLabel }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return
    const onDoc = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])
  const found = options.find((o) => o.value === value)
  // R2:value 非空但不在选项里(如 provider 已删)→ 显式标缺失,不静默回落 options[0] 骗人
  const missing = !found && !!value && !!missingLabel
  const cur = found || (missing ? { label: missingLabel } : (options[0] || { label: '' }))
  return (
    <div className="pill-wrap" ref={ref}>
      <button type="button" className={'pill' + ((danger || missing) ? ' danger' : '')} title={title} onClick={() => setOpen((v) => !v)}>
        {prefix}{cur.label} <span className="pill-caret">⌄</span>
      </button>
      {open && (
        <div className="pill-menu">
          {options.map((o) => (
            <div
              key={o.value}
              className={'pill-item' + (o.value === value ? ' active' : '')}
              onMouseDown={(e) => { e.preventDefault(); onChange(o.value); setOpen(false) }}
            >
              {o.label}{o.value === value ? '  ✓' : ''}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
