import { useEffect, useRef, useState } from 'react'
import { api, chatRequest, chatEvents } from './api.js'
import { CLIENT_CMDS, classifyInput } from './clientCommands.js'
import { streamVerb } from './status.js'
import { PERM_LABEL, EFFORT_LABEL, MODEL_LABEL } from './labels.js'
import { replayToBubbles } from './replay.js'
import { readSSE } from './readSSE.js'
import { useMessageOps } from './useMessageOps.js'
import { useToasts } from './useToasts.js'
import ProviderPanel from './ProviderPanel.jsx'
import MessageList from './MessageList.jsx'
import Composer from './Composer.jsx'

// 对话组件(业务层编排):持有 messages / 流式 / 命令分类 / 内联配置热切。
// 显示组件 = MessageList(消息)+ RunStatusDock(运行状态, 挂在 Composer 内);输入组件 = Composer。
export default function ChatView({ session, active = true, onRunningChange, onResume, onNewMemory, onOpenConfig, onApplySpec, onHydrated, onCloseTab, catalog, commands = [], providers = [], onSaveProvider, onDeleteProvider }) {
  const { id: session_id, cwd } = session   // session_id = slot id(ws_…)
  // 上下文上限/进度全由后端 /context 真值供给(ctxUsage),前端不再猜窗口分母(R-T);压缩由 CLI 原生 auto-compact 管。
  const [messages, setMessages] = useState([])   // 初值空:对话由 hydrate 一次填(单一水合,不读 session.messages)
  const [hydrating, setHydrating] = useState(true)   // 水合中:整屏"加载中…",不渲染半数据(铁律:不先空后闪)
  const [hydrateErr, setHydrateErr] = useState('')   // 水合失败:错误态 + 重试(不回落旧双请求)
  const [visibleCount, setVisibleCount] = useState(80)   // 只渲染最近 N 条,长历史动态加载
  const [busy, setBusy] = useState(false)
  const [stopping, setStopping] = useState(false)
  const [showProviders, setShowProviders] = useState(false)   // 提供商管理面板(内联"管理提供商…"用)
  const [ctxTokens, setCtxTokens] = useState(0)         // 当前上下文 token(最近一次 input)
  // 任务生命周期(单一信源):子代理 + 后台 shell 都是 SDK task。每项 {task_id, desc, task_type, status, lastTool, usage}。
  // task_type==="local_bash"=后台shell,其余=子代理;status: running|completed|failed|stopped。
  const [tasks, setTasks] = useState([])
  const [mcpServers, setMcpServers] = useState([])      // 活会话各 MCP 实时状态(get_mcp_status):健康灯 + 重连/启停
  const [ctxUsage, setCtxUsage] = useState(null)        // 精确上下文明细(get_context_usage):dock 弹层显示,**不进对话流**
  const [now, setNow] = useState(0)                     // 每秒跳动的"现在",驱动状态行用时实时刷新
  const [pendingPerms, setPendingPerms] = useState([])  // 待决权限请求:迁出正文气泡 → ActionDock 常驻可点(铁律2)
  const [queue, setQueue] = useState([])                // 忙时排队待发消息(可撤销/重编辑),轮末自动出队
  const [editDraft, setEditDraft] = useState(null)      // 取回编辑:把排队消息送回输入框
  const [bgRunning, setBgRunning] = useState(false)     // R2:刷新前发的轮仍在后端后台跑(R4 不杀);完成后重载 transcript 显示结果
  const scrollRef = useRef(null)
  const atBottomRef = useRef(true)   // 用户是否贴底(决定要不要自动滚到底)
  const abortRef = useRef(null)
  const rootRef = useRef(null)   // chatview 根:测 composer 实高,动态给 chat 底留白(防输入框遮挡内容)
  const busyRef = useRef(false)   // 给 stop() 的重试循环读最新在途态(state 闭包会过期)
  const msgSeqRef = useRef(0)     // 单调自增,给每轮流式消息发稳定 _id
  const streamIdRef = useRef(null)   // 当前在途流式消息的 _id(流式更新按它定位,防中途插气泡劫持)
  const queueSeqRef = useRef(0)
  const { patchLast, patchStreaming, patchTurn } = useMessageOps(setMessages, streamIdRef)
  const { toasts, pushToast, dismissToast } = useToasts()

  function scrollToBottom() {
    const el = scrollRef.current
    if (el) el.scrollTo(0, el.scrollHeight)
    atBottomRef.current = true
    setShowJump(false)
  }
  const [showJump, setShowJump] = useState(false)       // 不贴底时显示"↓ 回到底部"按钮
  function onChatScroll() {
    const el = scrollRef.current
    if (!el) return
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 40
    atBottomRef.current = atBottom
    setShowJump(!atBottom)
  }
  // 贴底才自动滚到底;在看历史(上滚了)则不打扰
  useEffect(() => {
    if (atBottomRef.current) scrollToBottom()
    else setShowJump(true)
  }, [messages])

  // 换记忆(/resume)后:session.messages 变 → 用新记忆的历史重放
  useEffect(() => {
    setMessages(replayToBubbles(session.messages))
    setVisibleCount(80)
    setTasks([])           // 换记忆=换对话, 清任务(子代理/后台 shell)跟踪
    setCtxTokens(0)        // L6:清上下文占用脏值,避免上一段记忆的残留(换记忆=换对话)
    setCtxUsage(null)
    setPendingPerms([])    // 换记忆=换对话, 清待决权限 + 排队消息
    setQueue([])
  }, [session.memory])

  // 上报运行态(供 App 算侧栏呼吸灯):busy true=轮在途, false=结束/空闲
  useEffect(() => {
    busyRef.current = busy
    onRunningChange && onRunningChange(session_id, busy)
  }, [busy])

  // 状态行用时:在途轮内每秒刷新"现在"(空闲不跑计时器,省渲染)
  useEffect(() => {
    if (!busy) return
    setNow(Date.now())
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [busy])

  // 轮末自动出队:上一轮结束(busy→false)且队列非空 → 取队首自动发送(完整队列闭环)。
  useEffect(() => {
    if (busy || queue.length === 0) return
    const next = queue[0]
    setQueue((q) => q.slice(1))
    handleSend(next.text, next.atts)
  }, [busy, queue])

  // R2 一次水合:挂载/刷新后,单端点取『对话 + 运行态』一次性铺满(见 hydrate)。
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { hydrate() }, [])
  // 防遮挡:composer 高度随输入行数/pills 变化,用 ResizeObserver 让 .chat 底留白动态跟随(替代写死的 padding-bottom)。
  // 依赖 hydrating:水合中 composer 不渲染 → 水合完成后重挂此 effect 才能绑到真 composer。
  useEffect(() => {
    if (hydrating) return
    const root = rootRef.current
    if (!root || typeof ResizeObserver === 'undefined') return
    const composer = root.querySelector('.composer')
    const chat = root.querySelector('.chat')
    if (!composer || !chat) return
    const sync = () => { chat.style.paddingBottom = (composer.offsetHeight + 28) + 'px' }
    const ro = new ResizeObserver(sync)
    ro.observe(composer)
    sync()
    return () => ro.disconnect()
  }, [hydrating])
  // 刷新前的轮还在后台跑(R4 没被杀)→ R3:① 订阅 live 续流实时续推(续写/权限卡可见)
  // ② 2.5s 轮询仅作【兜底】:live 流断/未起时,轮询到轮末做终态校正(单一职责,非第二套重挂)。
  useEffect(() => {
    if (!bgRunning) return
    const ac = new AbortController()
    subscribeLiveTail(ac.signal)        // R3:实时续推(transcript 回填见 hydrate;此处只续新帧)
    const t = setInterval(async () => {
      try {
        const r = await api.runtime(session_id, cwd)
        if (!r.inflight) { setBgRunning(false); await reconcileTranscript() }
      } catch { setBgRunning(false) }
    }, 2500)
    return () => { ac.abort(); clearInterval(t) }
  }, [bgRunning])

  // 轮末终态校正(单一信源):从后端 transcript 重载 canonical,替换 live 续写气泡。poll 与 live-tail done 共用。
  async function reconcileTranscript() {
    try {
      const m = await api.wsMessages(session_id, cwd)
      setMessages(replayToBubbles(m.messages || []))
      loadContextUsage()
    } catch { /* 取不到 → 保留现状 */ }
  }

  // R3 live 续流消费:刷新后订阅 /api/session/events,把当轮新帧实时喂给 handleEvent。
  // 续写气泡【懒建】(首个内容帧才建,避免空气泡)且【不写全局 streamIdRef】(用本流自己的 sid → 与 runTurn 不串台)。
  // 无活会话 → 空流即关,交给轮询兜底。
  async function subscribeLiveTail(signal) {
    let res
    try { res = await chatEvents(session_id, cwd, signal) } catch { return }
    if (!res.ok || !res.body) return
    let sid = null
    const ensureBubble = () => {
      if (sid != null) return
      sid = ++msgSeqRef.current
      setMessages((ms) => [...ms, { _id: sid, role: 'assistant', content: '', thinking: '', tools: [], hookLog: [], streaming: true, startedAt: Date.now(), tokensIn: 0, tokensOut: 0 }])
    }
    const NEEDS_BUBBLE = new Set(['text_delta', 'thinking_delta', 'tool_call', 'tool_result', 'usage_snapshot', 'turn_end', 'checkpoint', 'error'])
    let gotDone = false
    try {
      for await (const ev of readSSE(res.body)) {   // 单一信源拆帧(坏帧已在 readSSE 内跳过)
        if (ev.type === 'done') { gotDone = true; break }
        if (NEEDS_BUBBLE.has(ev.type)) ensureBubble()
        handleEvent(ev, sid)            // 按本流自己的 sid 定位(数据源唯一)
      }
    } catch { /* 断流/abort → 由轮询兜底 */ }
    finally {
      if (sid != null) patchTurn(sid, (m) => ({ ...m, streaming: false }))   // 闭包绑定本续写气泡,必中
    }
    if (gotDone) { setBgRunning(false); await reconcileTranscript() }   // R3②:done 主动收敛,不等 2.5s 轮询兜底
  }

  function abortInflight() {
    if (abortRef.current) {
      abortRef.current.abort()
      abortRef.current = null
    }
  }

  // 任务 upsert(按 task_id):不存在则建(默认 running),存在则合并补丁。单一信源驱动 dock。
  function upsertTask(task_id, patch) {
    if (!task_id) return
    setTasks((ts) => {
      const i = ts.findIndex((t) => t.task_id === task_id)
      if (i < 0) return [...ts, { task_id, status: 'running', ...patch }]
      const next = ts.slice()
      next[i] = { ...next[i], ...patch }
      return next
    })
  }

  // 直接强杀一个 task(后台 shell/子代理)= 点 X 像真终端即停。控制面,主 Agent 忙时也能停。
  // 乐观置 stopped(立即从 dock 消失);CLI 会再回 task_notification(stopped) 复核 + 让 AI 知晓。
  async function stopTask(task_id) {
    if (!task_id) return
    upsertTask(task_id, { status: 'stopped' })
    try {
      await api.stopTask(session_id, cwd, task_id)
    } catch (e) {
      patchLast((m) => ({ ...m, sys: [...(m.sys || []), '强杀失败:' + String(e.message || e)] }))
    }
  }

  // ESC / 停止:真打断在途轮(后端 interrupt), 带兜底重试。
  async function stop() {
    if (!busyRef.current || stopping) return
    setStopping(true)
    try {
      for (let i = 0; i < 8 && busyRef.current; i++) {
        api.sessionInterrupt(session_id, cwd).catch(() => {})
        await new Promise((r) => setTimeout(r, 1200))
      }
      if (busyRef.current) {          // 仍没停 → 中止本地流;后端会因 SSE 断连而真正打断当前轮
        abortInflight()
        patchStreaming((m) => ({ ...m, streaming: false, error: m.error || '⏹ 已停止' }))
        busyRef.current = false       // 同步置位(与 runTurn 一致),守卫即时放开
        setBusy(false)
      }
    } finally {
      setStopping(false)
    }
  }

  // 跑一轮:乐观气泡 + 流式消费(handleSend 与 手动 /compact 共用)。compacting=本轮是否 /compact。
  async function runTurn(sent, shown, compacting) {
    busyRef.current = true              // 同步置位(不等 [busy] effect 刷新):守卫即时生效,杜绝 check-set 竞态
    setBusy(true)
    if (bgRunning) setBgRunning(false)  // R3③:新轮起 → 交棒,停掉上一轮的 live tail(effect 清理 abort),避免双流并存
    const sid = ++msgSeqRef.current     // 本轮流式消息的稳定 id
    streamIdRef.current = sid
    setMessages((ms) => [
      ...ms,
      { role: 'user', content: shown },
      { _id: sid, role: 'assistant', content: '', thinking: '', tools: [], hookLog: [], streaming: true, startedAt: Date.now(), tokensIn: 0, tokensOut: 0, compacting },
    ])
    const ac = new AbortController()
    abortRef.current = ac
    // 永远按【本轮自己的 sid】清(闭包绑定),不读共享 streamIdRef.current —— 即便 HMR/重连/轮次错位
    // 把共享 ref 改写了,本轮 finally 也必中本轮气泡,根治"旧气泡卡进行中"。
    const clearThisTurn = (patch) => patchTurn(sid, patch)
    try {
      const res = await chatRequest(session_id, cwd, sent, ac.signal)
      if (!res.ok || !res.body) {
        // R2:错误响应(如删 provider 后 get() 404)带 {detail} → 读真因,不只报裸状态码
        let detail = ''
        try { detail = (await res.json())?.detail || '' } catch { /* 非 JSON body */ }
        throw new Error(detail || ('HTTP ' + res.status))
      }
      for await (const ev of readSSE(res.body)) {   // 单一信源拆帧(与 live tail 共用;坏帧在 readSSE 内跳过,不再单帧中断整轮)
        if (ev.type === 'done') break   // 语义结束即停 → 走 finally 关 streaming,不只靠 HTTP 流物理 EOF
        handleEvent(ev, sid)   // R3:显式传本轮 sid(不依赖全局 streamIdRef)
      }
    } catch (e) {
      if (e.name !== 'AbortError') clearThisTurn((m) => ({ ...m, error: String(e), streaming: false }))
    } finally {
      clearThisTurn((m) => ({ ...m, streaming: false }))         // 按本轮 sid 清,必中本轮气泡
      if (streamIdRef.current === sid) streamIdRef.current = null // CAS:仅当仍指向本轮才清,避免误伤已开始的新轮
      busyRef.current = false
      setBusy(false)
      if (abortRef.current === ac) abortRef.current = null
    }
  }

  // 发送编排(Composer 把 (text, atts) 交进来):命令分类 → 流式(上下文压缩由 CLI 原生 auto-compact 管,前端不插手)。
  async function handleSend(text, atts) {
    text = (text || '').trim()
    const a = atts || []
    if (busyRef.current || (!text && a.length === 0)) return
    const cls = classifyInput(text)
    if (cls.local) { await clientCmd(cls.name); return }   // 本地命令(/resume、/config 等)不发模型
    const sent = (a.length ? '（附件,请先用 Read 工具查看:' + a.map((x) => x.path).join(' , ') + '）\n\n' : '') + text
    const shown = (a.length ? '📎 ' + a.map((x) => x.name).join(', ') + (text ? '\n' : '') : '') + text
    await runTurn(sent, shown, text === '/compact')
  }

  function handleEvent(ev, sid = streamIdRef.current) {
    // R3:流式定位按【传入 sid】(各流自己的气泡),不读全局 streamIdRef → live tail 与 runTurn 不串台(数据源唯一)。
    const patchStreaming = (patch) => patchTurn(sid, patch)
    switch (ev.type) {
      case 'text_delta':
        patchStreaming((m) => ({ ...m, content: m.content + ev.text }))
        break
      case 'thinking_delta':
        patchStreaming((m) => ({ ...m, thinking: (m.thinking || '') + ev.text }))
        break
      case 'tool_call':
        // 子代理/后台 shell 不再靠工具流猜(改由 task_* 事件驱动);这里只存主 Agent 自己的工具(含 server 标记)。
        patchStreaming((m) => ({ ...m, tools: [...(m.tools || []), { id: ev.id, name: ev.name, input: ev.input, server: ev.server }] }))
        break
      case 'tool_result':
        patchStreaming((m) => {
          const tools = (m.tools || []).slice()
          const i = tools.findIndex((t) => t.id && t.id === ev.tool_use_id)
          if (i >= 0) tools[i] = { ...tools[i], result: ev.content, is_error: ev.is_error }
          else tools.push({ id: ev.tool_use_id, name: '(结果)', result: ev.content, is_error: ev.is_error, server: ev.server })
          return { ...m, tools }
        })
        break
      case 'task_started':   // 子代理/后台 shell 启动
        upsertTask(ev.task_id, { desc: ev.desc, task_type: ev.task_type, status: 'running', startedAt: Date.now() })
        break
      case 'task_progress': {   // 运行中:刷新描述 + 当前在用的工具(如 WebSearch)
        const patch = { lastTool: ev.last_tool_name, usage: ev.usage }
        if (ev.desc) patch.desc = ev.desc
        upsertTask(ev.task_id, patch)
        break
      }
      case 'task_notification':   // 完成/失败/停止(stop_task 强杀后 CLI 自动回流的也是这条)
        upsertTask(ev.task_id, { status: ev.status || 'completed', summary: ev.summary })
        break
      case 'hook':
        patchStreaming((m) => ({ ...m, hookLog: [...(m.hookLog || []), ev] }))
        if (ev.action === 'block') pushToast('🪝 已拦截' + (ev.tool ? ' · ' + ev.tool : '') + (ev.detail ? ' · ' + ev.detail : ''), 'warn')   // A7:拦截上浮告警
        break
      case 'rate_limit':   // 状态/告警 → Toast(输入框上方),不进正文
        pushToast('⏳ 触发限流(rate limit)', 'warn')
        break
      case 'mirror_error':   // 会话镜像写入失败(非致命:本地转写正常)
        pushToast('⚠ 会话镜像写入失败(本地转写正常)' + (ev.error ? ':' + ev.error : ''), 'warn')
        break
      case 'hook_event':     // CLI/用户配置的 hook 生命周期(需 include_hook_events)
        pushToast('🪝 ' + (ev.name || 'hook') + (ev.phase ? ' · ' + ev.phase : ''), 'info')
        break
      case 'permission_request':   // 迁出正文 → ActionDock 常驻待办(铁律2:Agent 卡等授权,按钮不能随正文滚走)
        setPendingPerms((ps) => [...ps, { request_id: ev.request_id, tool: ev.tool, input: ev.input }])
        break
      case 'checkpoint':
        patchStreaming((m) => (m.checkpoint ? m : { ...m, checkpoint: ev.user_message_id }))
        break
      case 'usage_snapshot':
        // 四项【独立】(input 不再含 cache);上下文占用 ctxTokens 由轮末 /context 精确拉取(单一权威源),不靠此帧。
        // running 胶囊 tokensIn/Out 唯一来源就是这里(R-V 不另起 token 计数)。
        patchStreaming((m) => ({ ...m, tokensIn: ev.input || m.tokensIn || 0, tokensOut: ev.output ?? m.tokensOut ?? 0,
          cacheRead: ev.cache_read ?? m.cacheRead, cacheCreation: ev.cache_creation ?? m.cacheCreation }))
        break
      case 'turn_end':
        patchStreaming((m) => ({
          ...m,
          content: (ev.result != null && ev.result !== '') ? ev.result : (m.content || ''),
          cost: (typeof ev.turn_cost === 'number') ? ev.turn_cost : ev.cost_usd,   // 本轮成本(差值,非累计);旧后端无 turn_cost 时回落
          error: ev.is_error ? (m.error || '(turn error)') : m.error,
        }))
        if (ev.is_error) pushToast('⚠ 本轮失败' + (ev.result ? ':' + String(ev.result).slice(0, 60) : ''), 'err')   // 2.4:失败也进固定 toast
        loadMcpStatus()       // 轮末刷新 MCP 实时状态(连接可能在轮内变化)
        loadContextUsage()    // R3:轮末拉一次精确上下文(=/context),驱动 ctxTokens/进度条的唯一权威源
        break
      case 'error':
        patchStreaming({ error: ev.message })
        pushToast('⚠ ' + (ev.message || '出错'), 'err')   // 2.4:错误也进固定 toast
        break
      default:
        break
    }
  }

  // 内联授权:热切(不重启),写 SoT + set_permission_mode。
  async function setPerm(mode) {
    try {
      const r = await api.setPermission(session_id, cwd, mode)
      onApplySpec && onApplySpec(session_id, r.session)
      if (r.live_applied === false) patchLast((m) => ({ ...m, sys: [...(m.sys || []), '⚙ 授权已保存,未即时热切,将于下一轮起生效'] }))
    } catch (e) {
      patchLast((m) => ({ ...m, error: '改授权失败:' + String(e.message || e) }))
    }
  }
  // 内联思考力度:写 SoT(spec.effort)→ 纯投影重建 → 下一轮生效
  async function setEffort(val) {
    try {
      const r = await api.wsPatch(session_id, cwd, { spec: { ...(session.spec || {}), effort: val || null } })
      onApplySpec && onApplySpec(session_id, r.session)
    } catch (e) {
      patchLast((m) => ({ ...m, error: '改思考力度失败:' + String(e.message || e) }))
    }
  }
  // 内联提供商:写 SoT(spec.provider_id)→ 失活重建(env 注入在(重)建时生效)。空=reclaude 零配。
  async function setProvider(id) {
    try {
      const r = await api.wsPatch(session_id, cwd, { spec: { ...(session.spec || {}), provider_id: id || null } })
      onApplySpec && onApplySpec(session_id, r.session)
      // 不再 abortInflight()/setBusy(false):改配置不打断在途轮;后端延迟失活到本轮跑完, 下一轮用新提供商重建
    } catch (e) {
      patchLast((m) => ({ ...m, error: '改提供商失败:' + String(e.message || e) }))
    }
  }
  // 内联模型:热切 set_model(不重启,下一轮生效)。
  async function setModel(val) {
    try {
      const r = await api.setModel(session_id, cwd, val || null)
      onApplySpec && onApplySpec(session_id, r.session)
      if (r.live_applied === false) patchLast((m) => ({ ...m, sys: [...(m.sys || []), '⚙ 模型已保存,未即时热切,将于下一轮起生效'] }))
    } catch (e) {
      patchLast((m) => ({ ...m, error: '改模型失败:' + String(e.message || e) }))
    }
  }

  // 文件回退:撤销该轮起的文件改动(rewind_files)。需活会话(检查点在活子进程里)。
  async function rewind(checkpoint) {
    if (!checkpoint || busy) return
    if (!window.confirm('撤销此响应对文件的改动?(回退到这轮之前的文件状态,对话历史不变)')) return
    try {
      const r = await api.rewind(session_id, cwd, checkpoint)
      patchLast((m) => ({ ...m, sys: [...(m.sys || []), r.ok ? '↩ 已撤销该轮文件改动' : '↩ 回退失败:会话已休眠,检查点已回收(发条消息唤醒后才能回退)'] }))
    } catch (e) {
      patchLast((m) => ({ ...m, sys: [...(m.sys || []), '↩ 回退失败:' + String(e.message || e)] }))
    }
  }

  // 推一条本地信息气泡(客户端命令的输出,不入记忆/不发模型)
  function pushInfo(text) {
    setMessages((ms) => [...ms, { role: 'assistant', content: text, local: true }])
  }

  // 消息队列:忙时入队 → ActionDock 显示(可撤销/重编辑)→ 轮末自动出队发送(见上方 dequeue effect)。
  function enqueue(text, atts) {
    setQueue((q) => [...q, { id: ++queueSeqRef.current, text, atts: atts || [] }])
  }
  function cancelQueued(i) { setQueue((q) => q.filter((_, j) => j !== i)) }
  function editQueued(i) {
    setQueue((q) => {
      const item = q[i]
      if (item) setEditDraft({ text: item.text, atts: item.atts, _k: ++queueSeqRef.current })   // 送回输入框
      return q.filter((_, j) => j !== i)
    })
  }

  // 精确上下文明细(get_context_usage = CLI /context):点 🧠 拉取 → 存 state → dock 弹层显示。
  // **不再 pushInfo 成对话气泡**(那会在流式途中插气泡、劫持流式更新;且状态≠正文)。
  async function loadContextUsage() {
    try {
      const r = await api.contextUsage(session_id, cwd)
      const u = r.usage || {}
      setCtxUsage(u)
      if (typeof u.totalTokens === 'number') setCtxTokens(u.totalTokens)   // R3:当前上下文占用的唯一权威源(=/context),替代被污染的累计 input
    } catch (e) {
      setCtxUsage({ error: String(e.message || e) })
    }
  }

  // R2 一次水合(归一):前端=纯视图,刷新/重挂时从【后端单端点真相】一次重建对话 + 运行态(铁律4)。
  // 单一路径:失败不回落旧双请求(wsMessages+runtime),直接进错误态 → 用户重试(铁律1/8)。
  async function hydrate() {
    setHydrating(true)
    setHydrateErr('')
    try {
      const r = await api.wsHydrate(session_id, cwd)    // 单端点:{session, cwd, messages, runtime}
      setMessages(replayToBubbles(r.messages || []))
      const rt = r.runtime || {}
      setPendingPerms(rt.pendingPerms || [])            // 未决权限重现(L2:不再刷新即丢→卡死)
      setTasks(rt.tasks || [])                          // 活跃子代理/后台shell 重建 dock(L3:刷新不再变幽灵)
      setMcpServers(rt.mcpServers || [])
      const u = rt.context || {}
      if (typeof u.totalTokens === 'number') { setCtxUsage(u); setCtxTokens(u.totalTokens) }
      setBgRunning(!!rt.inflight)                        // 刷新前的轮是否还在后台跑(R4 不杀)
      onHydrated && onHydrated(session_id, r.session, r.messages || [])   // 补 slot 元信息(解时序)+ 同步 open.messages
    } catch (e) {
      setHydrateErr(String(e.message || e))             // 错误如实显示,不静默吞
    } finally {
      setHydrating(false)
    }
  }

  // MCP 实时状态(get_mcp_status)+ 热重连/启停(不重启会话)。无活会话静默(空列表 → 不显示灯)。
  async function loadMcpStatus() {
    try { const r = await api.mcpStatus(session_id, cwd); setMcpServers(r.mcpServers || []) } catch { /* 无活会话 → 不显示 */ }
  }
  async function reconnectMcp(name) {
    try { await api.mcpReconnect(session_id, cwd, name); await loadMcpStatus() }
    catch (e) { patchLast((m) => ({ ...m, sys: [...(m.sys || []), 'MCP 重连失败:' + String(e.message || e)] })) }
  }
  async function toggleMcp(name, enabled) {
    try { await api.mcpToggle(session_id, cwd, name, enabled); await loadMcpStatus() }
    catch (e) { patchLast((m) => ({ ...m, sys: [...(m.sys || []), 'MCP 启停失败:' + String(e.message || e)] })) }
  }

  // 客户端命令分发(本地处理,不发模型)。返回 true = 已处理。
  async function clientCmd(name) {
    const act = CLIENT_CMDS[name]
    if (!act) return false
    if (act === 'switch') { onResume && onResume(); return true }
    if (act === 'config') { onOpenConfig && onOpenConfig(); return true }   // 配置面板入口在左侧会话卡片(ProjectView)
    if (act === 'newmem') { onNewMemory && onNewMemory(); return true }
    if (act === 'subagents') {
      let ids = []
      try { const r = await api.subagents(session_id, cwd); ids = r.subagents || [] } catch (e) { pushInfo('取子代理失败:' + String(e.message || e)); return true }
      if (ids.length === 0) { pushInfo('本会话还没有子代理记录(或会话未活跃)。'); return true }
      const blocks = []
      for (const id of ids.slice(0, 20)) {
        let msgs = []
        try { msgs = (await api.subagentMessages(session_id, cwd, id)).messages || [] } catch { msgs = [] }
        const preview = msgs.slice(0, 6).map((m) => `  - **${m.role}**: ${(m.text || '').replace(/\n+/g, ' ').slice(0, 120)}`).join('\n')
        blocks.push(`**子代理 \`${id}\`**(${msgs.length} 条)\n${preview || '  (无内容)'}`)
      }
      pushInfo(['**子代理回看**(读磁盘 transcript)', '', ...blocks].join('\n\n'))
      return true
    }
    if (act === 'cost') {
      const items = messages.filter((m) => typeof m.cost === 'number')
      const total = items.reduce((s, m) => s + m.cost, 0)
      pushInfo(items.length
        ? `**本会话累计花费**(本地汇总,仅当前已加载的 ${items.length} 轮)\n\n- 合计:**$${total.toFixed(5)}**\n\n> 跨重启的完整用量见 \`/usage\`、上下文占用见 \`/context\`。`
        : '本会话当前还没有带费用的轮次。完整订阅用量见 `/usage`。')
      return true
    }
    if (act === 'doctor') {
      let health = {}
      try { health = await api.health() } catch (e) { health = { ok: false, error: String(e.message || e) } }
      const sp = session.spec || {}
      pushInfo([
        '**诊断 /doctor**',
        '',
        `- 后端:${health.ok ? '✅ 正常' : '❌ ' + (health.error || '不可达')}`,
        `- CLI:\`${health.cli_path || '(未知)'}\``,
        `- 工作目录:\`${cwd || '(默认)'}\``,
        `- 当前记忆:\`${session.memory || '(空白)'}\``,
        `- 模型:${MODEL_LABEL[sp.model] || sp.model || '默认'} · 授权:${PERM_LABEL[sp.permission_mode] || sp.permission_mode || '默认'} · 思考:${EFFORT_LABEL[sp.effort] || sp.effort || '默认'}`,
      ].join('\n'))
      return true
    }
    if (act === 'help') {
      pushInfo([
        '**可用命令与控件**',
        '',
        '**本地命令**(`/` 唤出):',
        '- `/new`(=`/clear`)同一会话开新对话:清空上下文、配置不变',
        '- `/resume` 切换到某段已有记忆 / 新建空白记忆',
        '- `/config` 打开会话配置面板',
        '- `/cost` 本会话累计花费 · `/doctor` 运行诊断',
        '',
        '**服务端命令**:输入 `/` 可见(如 `/context`、`/usage`、`/review`、`/security-review` 等),直接发送执行。',
        '',
        '**输入框下方内联控件**:授权模式 / 思考力度 / 模型(随选随生效,下一轮起);`＋` 添加图片或文件附件;`@` 引用项目文件。',
        '',
        '**回退**:改过文件的回复末尾有「↩ 撤销文件改动」,可把文件回退到那一轮之前(对话历史不变)。',
      ].join('\n'))
      return true
    }
    return false
  }

  // 逐工具批准:允许 / 拒绝 / 本会话 always。**只有后端确认 ok 才标已决**(P0-4 不乐观)。
  async function decide(requestId, decision) {
    let ok = false
    try {
      const r = await api.permissionDecision(session_id, cwd, requestId, decision)
      ok = !!(r && r.ok)
    } catch { ok = false }
    if (ok) {   // P0-4 不乐观:只有后端确认才移除卡片
      setPendingPerms((ps) => ps.filter((p) => p.request_id !== requestId))
      pushToast('✓ 已' + (decision === 'deny' ? '拒绝' : decision === 'always' ? '允许(本会话 always)' : '允许'), 'info')
    } else {
      setPendingPerms((ps) => ps.map((p) => (p.request_id === requestId
        ? { ...p, failed: '请求已过期或会话已结束,未生效(可重试)' } : p)))
    }
  }

  // AskUserQuestion:用户点了某个选项 → 以"答案"回传给模型(后端转 deny.message,实测模型能收到并据此继续)。
  async function answerQuestion(requestId, answerText) {
    let ok = false
    try {
      const r = await api.permissionDecision(session_id, cwd, requestId, 'answer', answerText)
      ok = !!(r && r.ok)
    } catch { ok = false }
    if (ok) {
      setPendingPerms((ps) => ps.filter((p) => p.request_id !== requestId))
      pushToast('✓ 已回答:' + String(answerText).slice(0, 40), 'info')
    } else {
      setPendingPerms((ps) => ps.map((p) => (p.request_id === requestId
        ? { ...p, failed: '回答未生效(可能已过期),可重试' } : p)))
    }
  }

  // 任务分流给 dock:local_bash=后台 shell,其余=子代理。只展示在跑的(running);终态(完成/失败/停止)自动消失。
  const liveTasks = tasks.filter((t) => t.status === 'running')
  const shells = liveTasks.filter((t) => t.task_type === 'local_bash')
  const subagents = liveTasks.filter((t) => t.task_type !== 'local_bash')
  // 成本(单源):m.cost 现在是本轮成本(turn_cost 差值)→ 累计=sum(跨重建安全);本轮=最近一条。
  const sessionCost = messages.reduce((s, m) => s + (typeof m.cost === 'number' ? m.cost : 0), 0)
  let lastTurnCost = null
  for (let i = messages.length - 1; i >= 0; i--) { if (typeof messages[i].cost === 'number') { lastTurnCost = messages[i].cost; break } }
  // 2.4 主 Agent 运行态(移出气泡 → dock):从当前流式那条派生 动词/用时/token/工具失败。
  const activeMsg = messages.find((m) => m.streaming)
  const running = activeMsg ? {
    verb: streamVerb(activeMsg),
    startedAt: activeMsg.startedAt,
    tokensIn: activeMsg.tokensIn || 0,
    tokensOut: activeMsg.tokensOut || 0,
    cacheRead: activeMsg.cacheRead || 0,         // 缓存命中(R-T 四项明细之一)
    cacheCreation: activeMsg.cacheCreation || 0, // 缓存创建
    toolFails: (activeMsg.tools || []).filter((t) => t.is_error === true).length,
  } : null
  // C2 检查点时间线:列出所有可回退的轮(assistant + checkpoint),dock 选任一回退(替代只指最近一轮)。
  const checkpoints = []
  messages.forEach((m) => {
    if (m.checkpoint && m.role === 'assistant' && !m.streaming) {
      const hasEdit = (m.tools || []).some((t) => /^(Edit|Write|NotebookEdit|MultiEdit)$/.test(t.name || ''))
      checkpoints.push({ id: m.checkpoint, n: checkpoints.length + 1, preview: (m.content || '').replace(/\s+/g, ' ').slice(0, 40), hasEdit })
    }
  })
  // C2 用量明细:有成本/token 的轮(本地汇总,与 sessionCost 同源)。
  const usageTurns = messages
    .filter((m) => m.role === 'assistant' && (typeof m.cost === 'number' || m.tokensOut || m.tokensIn))
    .map((m, i) => ({ n: i + 1, cost: m.cost, tokensIn: m.tokensIn || 0, tokensOut: m.tokensOut || 0 }))

  return (
    <div className="chatview" ref={rootRef} style={{ display: active ? 'flex' : 'none' }}>
      <div className="chat-head">
        <span className="sub" title={cwd}>对话 · {shortDir(cwd)}</span>
        <span className="head-actions">
          {onCloseTab && <button className="ghost" title="关闭页签(停子进程, 会话保留)" onClick={() => onCloseTab(session_id, cwd)}>✕ 关闭</button>}
        </span>
      </div>

      {hydrating ? (
        <main className="chat"><div className="empty"><p className="sub">加载中…</p></div></main>
      ) : hydrateErr ? (
        <main className="chat"><div className="empty"><p className="sub">加载失败:{hydrateErr} <button className="ghost" onClick={hydrate}>重试</button></p></div></main>
      ) : (
        <>
      <main className="chat" ref={scrollRef} onScroll={onChatScroll}>
        <MessageList
          messages={messages}
          visibleCount={visibleCount}
          onLoadEarlier={() => setVisibleCount((c) => c + 80)}
          cwd={cwd}
          now={now}
        />
      </main>

      {showJump && (
        <button className="jump-bottom" onClick={scrollToBottom} title="回到底部">↓</button>
      )}

      <Composer
        session={session}
        cwd={cwd}
        busy={busy}
        stopping={stopping}
        ctxTokens={ctxTokens}
        sessionCost={sessionCost}
        lastTurnCost={lastTurnCost}
        running={running}
        now={now}
        checkpoints={checkpoints}
        usageTurns={usageTurns}
        onRewind={rewind}
        shells={shells}
        subagents={subagents}
        commands={commands}
        catalog={catalog}
        providers={providers}
        onSend={handleSend}
        onStop={stop}
        onStopTask={stopTask}
        ctxUsage={ctxUsage}
        onCtxClick={loadContextUsage}
        mcpServers={mcpServers}
        onLoadMcp={loadMcpStatus}
        onReconnectMcp={reconnectMcp}
        onToggleMcp={toggleMcp}
        onSetProvider={setProvider}
        onSetPerm={setPerm}
        onSetEffort={setEffort}
        onSetModel={setModel}
        onManageProviders={() => setShowProviders(true)}
        perms={pendingPerms}
        queue={queue}
        toasts={toasts}
        bgRunning={bgRunning}
        editDraft={editDraft}
        onPerm={decide}
        onAnswer={answerQuestion}
        onEnqueue={enqueue}
        onEditQueued={editQueued}
        onCancelQueued={cancelQueued}
        onDismissToast={dismissToast}
      />
        </>
      )}

      {showProviders && (
        <ProviderPanel
          providers={providers}
          onSave={onSaveProvider}
          onDelete={onDeleteProvider}
          onReferences={(id) => api.providerReferences(id)}
          onClose={() => setShowProviders(false)}
        />
      )}
    </div>
  )
}

function shortDir(d) {
  if (!d) return '(默认)'
  const parts = d.replace(/[\\/]+$/, '').split(/[\\/]/)
  return parts.length <= 2 ? d : '…/' + parts.slice(-2).join('/')
}
