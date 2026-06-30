import { useEffect, useRef, useState } from 'react'
import { fmtElapsed, fmtTokens } from './status.js'

// 运行状态显示(输入框下方,与渠道/权限/思考/模型 pills 同一行,靠右):
// 上下文 Token + 🤖子代理 / 🖥后台shell(各可展开查看 + 直接强杀)。
// **不显示"主 Agent 执行中"**——对话气泡流式本身就是主 Agent 提示(用户:区域已有提示)。
// 子代理/shell 都是 SDK task(由 ChatView 的 task_* 事件驱动,已过滤为 running)。
// 纯展示:数据经 props 进,**强杀经 onStopTask(task_id) 出**(直接停,像真终端,不发消息让 AI 结束)。
export default function RunStatusDock({ ctxTokens = 0, sessionCost = 0, lastTurnCost = null, running = null, now = 0, checkpoints = [], usageTurns = [], onRewind, shells = [], subagents = [], mcpServers = [], ctxUsage = null, onStopTask, onCtxClick, onLoadMcp, onReconnectMcp, onToggleMcp }) {
  const [openShell, setOpenShell] = useState(false)
  const [openSub, setOpenSub] = useState(false)
  const [openMcp, setOpenMcp] = useState(false)
  const [openCtx, setOpenCtx] = useState(false)
  const [openCp, setOpenCp] = useState(false)       // C2 检查点时间线弹层
  const [openUsage, setOpenUsage] = useState(false)  // C2 用量明细弹层
  const ref = useRef(null)
  useEffect(() => {
    if (!openShell && !openSub && !openMcp && !openCtx && !openCp && !openUsage) return
    const onDoc = (e) => { if (ref.current && !ref.current.contains(e.target)) { setOpenShell(false); setOpenSub(false); setOpenMcp(false); setOpenCtx(false); setOpenCp(false); setOpenUsage(false) } }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [openShell, openSub, openMcp, openCtx, openCp, openUsage])

  const hasCtx = ctxTokens > 0
  const hasShell = shells.length > 0
  const hasSub = subagents.length > 0
  const hasMcp = mcpServers.length > 0
  const hasCost = sessionCost > 0
  const hasCp = checkpoints.length > 0
  if (!hasCtx && !hasShell && !hasSub && !hasMcp && !hasCost && !running && !hasCp) return null   // 空闲零干扰

  // 分母/进度全用后端 /context 真值(ctxUsage),前端不再猜窗口上限(R-T)。
  const pct = hasCtx && ctxUsage ? Math.min(100, Math.round(ctxUsage.percentage || 0)) : 0
  const color = pct >= 90 ? 'var(--err)' : pct >= 70 ? '#eab308' : 'var(--accent)'
  const mcpBad = mcpServers.filter((s) => s.status === 'failed' || s.status === 'needs-auth').length
  const mcpDot = (st) => st === 'connected' ? '#22c55e' : st === 'pending' ? '#eab308' : st === 'disabled' ? 'var(--muted)' : 'var(--err)'

  return (
    <div className="runstat" ref={ref}>
      <span className="rs-spacer" />{/* 把状态全部推到本行最右(pills 在左) */}
      {running && (
        <span className="rs-pill run" title="主 Agent 运行中(用时 · ↓输出 ↑输入 ⚡缓存命中 ✎缓存创建 token)">
          ✻ {running.verb}… {fmtElapsed(now - (running.startedAt || now))}
          {running.tokensOut > 0 && <> · ↓{fmtTokens(running.tokensOut)}</>}
          {running.tokensIn > 0 && <> ↑{fmtTokens(running.tokensIn)}</>}
          {running.cacheRead > 0 && <> ⚡{fmtTokens(running.cacheRead)}</>}
          {running.cacheCreation > 0 && <> ✎{fmtTokens(running.cacheCreation)}</>}
          {running.toolFails > 0 && <span className="rs-fail"> · ✗{running.toolFails}</span>}
        </span>
      )}
      {hasCost && (
        <span className="rs-shwrap">
          <button className="rs-pill cost act"
            onClick={() => { setOpenUsage((v) => !v); setOpenCp(false); setOpenCtx(false); setOpenMcp(false); setOpenSub(false); setOpenShell(false) }}
            title="本会话用量(本地汇总,仅已加载轮)。点开看按轮成本/token 明细。">
            💰 ${sessionCost.toFixed(4)} ▴
          </button>
          {openUsage && (
            <div className="rs-pop">
              <div className="rs-shrow"><span className="rs-cmd">累计({usageTurns.length} 轮)· 本轮 ${(lastTurnCost || 0).toFixed(5)}</span><span className="rs-st">${sessionCost.toFixed(5)}</span></div>
              {usageTurns.slice().reverse().map((u, i) => (
                <div className="rs-shrow" key={i}>
                  <span className="rs-cmd">#{u.n} ↓{fmtTokens(u.tokensOut)} ↑{fmtTokens(u.tokensIn)}</span>
                  <span className="rs-st">{typeof u.cost === 'number' ? '$' + u.cost.toFixed(5) : '—'}</span>
                </div>
              ))}
            </div>
          )}
        </span>
      )}
      {hasCp && (
        <span className="rs-shwrap">
          <button className="rs-pill act rs-rewind"
            onClick={() => { setOpenCp((v) => !v); setOpenUsage(false); setOpenCtx(false); setOpenMcp(false); setOpenSub(false); setOpenShell(false) }}
            title="检查点时间线:把文件回退到某一轮改动之前(对话历史不变)。仅活跃会话可用 —— 休眠后检查点回收即失效">
            ↩ 检查点 {checkpoints.length} ▴
          </button>
          {openCp && (
            <div className="rs-pop">
              {checkpoints.slice().reverse().map((cp) => (
                <div className="rs-shrow" key={cp.id} title={cp.preview}>
                  <span className="rs-cmd">#{cp.n} {cp.hasEdit ? '✎ ' : ''}{cp.preview || '(无预览)'}</span>
                  <button className="rs-stop" onClick={() => onRewind && onRewind(cp.id)}>回退到此前</button>
                </div>
              ))}
            </div>
          )}
        </span>
      )}
      {hasCtx && (
        <span className="rs-shwrap">
          <button className="rs-pill act"
            onClick={() => { const v = !openCtx; setOpenCtx(v); setOpenMcp(false); setOpenSub(false); setOpenShell(false); if (v && onCtxClick) onCtxClick() }}
            title={`当前上下文 ${ctxTokens} / 最大 ${ctxUsage?.maxTokens ?? '?'}(${pct}%)。点开看精确分项与自动压缩状态(= /context)。`}>
            🧠 {fmtTokens(ctxTokens)}/{ctxUsage?.maxTokens ? fmtTokens(ctxUsage.maxTokens) : '?'}
            <span className="rs-bar"><span className="rs-fill" style={{ width: pct + '%', background: color }} /></span>
          </button>
          {openCtx && (
            <div className="rs-pop">
              {ctxUsage == null ? (
                <div className="rs-shrow"><span className="rs-cmd">加载中…</span></div>
              ) : ctxUsage.error ? (
                <div className="rs-shrow"><span className="rs-cmd">取明细失败:{ctxUsage.error}</span></div>
              ) : (
                <>
                  <div className="rs-shrow"><span className="rs-cmd">合计(精确,= /context)</span><span className="rs-st">{ctxUsage.totalTokens || 0}/{ctxUsage.maxTokens || '?'}({ctxUsage.percentage || 0}%)</span></div>
                  {ctxUsage.rawMaxTokens && ctxUsage.rawMaxTokens !== ctxUsage.maxTokens && (
                    <div className="rs-shrow"><span className="rs-cmd">原窗口(raw)</span><span className="rs-st">{ctxUsage.rawMaxTokens}</span></div>
                  )}
                  <div className="rs-shrow"><span className="rs-cmd">模型</span><span className="rs-st">{ctxUsage.model || '?'}</span></div>
                  {typeof ctxUsage.isAutoCompactEnabled === 'boolean' && (
                    <div className="rs-shrow"><span className="rs-cmd">自动压缩(SDK 原生)</span><span className="rs-st">{ctxUsage.isAutoCompactEnabled ? '开' : '关'}{ctxUsage.autoCompactThreshold ? ' @ ' + fmtTokens(ctxUsage.autoCompactThreshold) : ''}</span></div>
                  )}
                  {(ctxUsage.categories || []).filter((c) => (c.tokens || 0) > 0).map((c, i) => (
                    <div className="rs-shrow" key={i}><span className="rs-cmd">{c.name}</span><span className="rs-st">{c.tokens}</span></div>
                  ))}
                </>
              )}
            </div>
          )}
        </span>
      )}

      {hasMcp && (
        <span className="rs-shwrap">
          <button className="rs-pill act" onClick={() => { const v = !openMcp; setOpenMcp(v); setOpenShell(false); setOpenSub(false); setOpenCtx(false); if (v && onLoadMcp) onLoadMcp() }} title="MCP 服务实时状态(点开可热重连/启停,不重启会话)">
            🔗 MCP{mcpBad > 0 ? ' ⚠' + mcpBad : ' ✓'} ▴
          </button>
          {openMcp && (
            <div className="rs-pop">
              {mcpServers.map((s, i) => (
                <div className="rs-shrow" key={s.name || i} title={s.error || s.status}>
                  <span className="rs-dot" style={{ background: mcpDot(s.status), animation: 'none' }} />
                  <span className="rs-cmd">{s.name}{Array.isArray(s.tools) ? ' · ' + s.tools.length + ' 工具' : ''}</span>
                  <span className="rs-st">{s.status}</span>
                  {(s.status === 'failed' || s.status === 'needs-auth') && <button className="rs-stop" onClick={() => onReconnectMcp && onReconnectMcp(s.name)}>重连</button>}
                  {s.status !== 'disabled'
                    ? <button className="rs-stop" onClick={() => onToggleMcp && onToggleMcp(s.name, false)}>禁用</button>
                    : <button className="rs-stop" onClick={() => onToggleMcp && onToggleMcp(s.name, true)}>启用</button>}
                </div>
              ))}
            </div>
          )}
        </span>
      )}

      {hasSub && (
        <span className="rs-shwrap">
          <button className="rs-pill act" onClick={() => { setOpenSub((v) => !v); setOpenShell(false); setOpenMcp(false); setOpenCtx(false) }} title="子代理(主 Agent 派生的并行任务,点开可直接停止)">
            🤖 {subagents.length} 子代理 ▴
          </button>
          {openSub && (
            <div className="rs-pop">
              {subagents.map((sa, i) => (
                <div className="rs-shrow" key={sa.task_id || i} title={sa.desc}>
                  <span className="rs-dot" />
                  <span className="rs-cmd">{sa.desc || '子代理'}</span>
                  <span className="rs-st">{sa.lastTool ? '正在用 ' + sa.lastTool : '运行中'}</span>
                  {sa.task_id && <button className="rs-stop" onClick={() => onStopTask && onStopTask(sa.task_id)}>停止</button>}
                </div>
              ))}
            </div>
          )}
        </span>
      )}

      {hasShell && (
        <span className="rs-shwrap">
          <button className="rs-pill act" onClick={() => { setOpenShell((v) => !v); setOpenSub(false); setOpenMcp(false); setOpenCtx(false) }} title="后台 shell(点开可直接停止)">
            🖥 {shells.length} shell ▴
          </button>
          {openShell && (
            <div className="rs-pop">
              {shells.map((sh, i) => (
                <div className="rs-shrow" key={sh.task_id || i} title={sh.desc}>
                  <span className="rs-dot" />
                  <span className="rs-cmd">{sh.desc || '后台 shell'}</span>
                  <span className="rs-st">运行中</span>
                  {sh.task_id && <button className="rs-stop" onClick={() => onStopTask && onStopTask(sh.task_id)}>停止</button>}
                </div>
              ))}
            </div>
          )}
        </span>
      )}
    </div>
  )
}
