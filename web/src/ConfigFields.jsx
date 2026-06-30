// 共享配置字段组(提供商 / 权限 / 工具 / 继承全局MCP / MCP / Hooks),新建 Agent · 模板 · 重配 共用。
import { useEffect, useState } from 'react'
import { api } from './api.js'

const PERM_LABELS = {
  '': '默认(继承 CLI)',
  default: 'default(逐个询问)',
  acceptEdits: 'acceptEdits(自动接受编辑)',
  plan: 'plan(只读规划)',
  bypassPermissions: 'bypassPermissions(全放行)',
}

const SS_LABELS = {
  all: '全部(项目 CLAUDE.md + 全局)',
  project: '仅项目',
  isolated: '隔离(都不加载)',
}

const ACTIONS_BY_EVENT = {
  on_tool_pre: ['block', 'audit', 'rewrite_input'],
  on_tool_post: ['audit'],
  on_before_send: ['inject'],
  on_turn_end: ['audit'],
}

export default function ConfigFields({ spec, setSpec, catalog, providers = [] }) {
  const set = (patch) => setSpec((s) => ({ ...s, ...patch }))
  const [globalMcp, setGlobalMcp] = useState([])   // 全局 MCP 名字(供"继承全局 MCP"勾选)
  useEffect(() => { api.mcp().then((d) => setGlobalMcp(Object.keys(d.global || {}))).catch(() => {}) }, [])
  function toggleMcpRef(n, on) {
    setSpec((s) => {
      const cur = new Set(s.mcp_refs || [])
      if (on) cur.add(n); else cur.delete(n)
      return { ...s, mcp_refs: [...cur] }
    })
  }

  function cycleTool(name) {
    setSpec((s) => {
      const cur = s.tool_states[name]
      const next = cur === undefined ? 'allow' : cur === 'allow' ? 'deny' : undefined
      const ts = { ...s.tool_states }
      if (next === undefined) delete ts[name]
      else ts[name] = next
      return { ...s, tool_states: ts }
    })
  }
  function addHook() {
    set({
      hooks: [
        ...spec.hooks,
        { event: 'on_tool_pre', action: 'block', toolsText: '', reason: '', text: '', patchText: '' },
      ],
    })
  }
  function updHook(i, patch) {
    setSpec((s) => {
      const hooks = s.hooks.slice()
      hooks[i] = { ...hooks[i], ...patch }
      return { ...s, hooks }
    })
  }
  function rmHook(i) {
    setSpec((s) => ({ ...s, hooks: s.hooks.filter((_, j) => j !== i) }))
  }

  const perms = ['', ...(catalog.permission_modes || [])]
  const events = catalog.hook_events || ['on_tool_pre', 'on_tool_post', 'on_before_send', 'on_turn_end']
  const ssModes = catalog.setting_sources_modes || ['all', 'project', 'isolated']

  return (
    <>
      <div className="field">
        <label>AI 提供商 <span className="sub">空 = reclaude 内置零配</span></label>
        <select value={spec.provider_id || ''} onChange={(e) => set({ provider_id: e.target.value })}>
          <option value="">reclaude(内置)</option>
          {providers.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </div>

      <div className="field">
        <label>上下文 <span className="sub">窗口大小(reclaude 官方模型)</span></label>
        <div className="ctx-grid">
          <label className="ctx-item">
            <span>上下文窗口</span>
            <select value={spec.context_1m ? '1m' : '200k'} onChange={(e) => set({ context_1m: e.target.value === '1m' })}>
              <option value="200k">200K(默认)</option>
              <option value="1m">1M(opus/sonnet · 官方渠道)</option>
            </select>
          </label>
        </div>
        <p className="sub note">1M = 模型名加 <code>[1m]</code>(仅 reclaude 官方 opus/sonnet;代理/GPT 模型不吃此开关,窗口由模型真值决定)。上下文涨满由 <strong>CLI 原生 auto-compact 自动压缩</strong>(无需配置);随时可手动 <code>/compact</code>。</p>
      </div>

      <div className="field">
        <label>继承全局 MCP <span className="sub">勾选的在建会话时导入项目(替换 {'${projectDir}'})</span></label>
        {globalMcp.length === 0 ? (
          <p className="sub note">全局还没有 MCP(顶栏 🔗 MCP 里添加可靠源)。</p>
        ) : (
          <div className="mcpref-list">
            {globalMcp.map((n) => (
              <label className="pick-row" key={n}>
                <input type="checkbox" checked={(spec.mcp_refs || []).includes(n)} onChange={(e) => toggleMcpRef(n, e.target.checked)} />
                <span className="prov-name">{n}</span>
              </label>
            ))}
          </div>
        )}
      </div>

      <div className="field">
        <label>权限模式</label>
        <select value={spec.permission_mode} onChange={(e) => set({ permission_mode: e.target.value })}>
          {perms.map((m) => (
            <option key={m} value={m}>{PERM_LABELS[m] || m}</option>
          ))}
        </select>
        {spec.permission_mode === 'bypassPermissions' && (
          <p className="permwarn">
            ⚠ 全放行:工具不经任何权限检查。只有 <code>on_tool_pre + block</code> 规则能真正阻断;
            <code>audit</code> 仅记录、不拦截。
          </p>
        )}
      </div>

      <div className="field">
        <label>设置 / MCP 加载来源</label>
        <select value={spec.setting_sources_mode} onChange={(e) => set({ setting_sources_mode: e.target.value })}>
          {ssModes.map((m) => (
            <option key={m} value={m}>{SS_LABELS[m] || m}</option>
          ))}
        </select>
        <p className="sub note">项目级 <code>.mcp.json</code> / <code>CLAUDE.md</code> 在「全部 / 仅项目」时从工作目录加载。</p>
      </div>

      <div className="field">
        <label>工具 <span className="sub">点击循环:默认 → 允许 → 禁止</span></label>
        <div className="tool-grid">
          {(catalog.builtin_tools || []).map((t) => {
            const st = spec.tool_states[t]
            return (
              <button key={t} className={'toolchip ' + (st || 'def')} onClick={() => cycleTool(t)}>
                {t}<em>{st === 'allow' ? '允许' : st === 'deny' ? '禁止' : '默认'}</em>
              </button>
            )
          })}
        </div>
        <input
          className="inp"
          placeholder="额外允许的工具名(逗号分隔,如 mcp__fs__read_file)"
          value={spec.custom_tools}
          onChange={(e) => set({ custom_tools: e.target.value })}
        />
      </div>

      <div className="field">
        <label>MCP servers <span className="sub">JSON 对象</span></label>
        <textarea
          className="ta mono"
          rows={4}
          value={spec.mcp_text}
          onChange={(e) => set({ mcp_text: e.target.value })}
          placeholder='{"fs":{"type":"stdio","command":"npx","args":["-y","@modelcontextprotocol/server-filesystem","D:/tmp"]}}'
        />
      </div>

      <div className="field">
        <div className="row-head">
          <label>Hooks <span className="sub">声明式规则</span></label>
          <button className="ghost" onClick={addHook}>+ 规则</button>
        </div>
        {spec.hooks.length === 0 && (
          <p className="sub">无规则。例:on_tool_pre + block + Bash = 禁止该 Agent 跑命令。</p>
        )}
        {spec.hooks.map((h, i) => {
          const actions = ACTIONS_BY_EVENT[h.event] || ['audit']
          const action = actions.includes(h.action) ? h.action : actions[0]
          const isTool = h.event === 'on_tool_pre' || h.event === 'on_tool_post'
          return (
            <div className="hookrow" key={i}>
              <div className="hookline">
                <select
                  value={h.event}
                  onChange={(e) => {
                    const ev = e.target.value
                    updHook(i, { event: ev, action: (ACTIONS_BY_EVENT[ev] || ['audit'])[0] })
                  }}
                >
                  {events.map((ev) => <option key={ev} value={ev}>{ev}</option>)}
                </select>
                <select value={action} onChange={(e) => updHook(i, { action: e.target.value })}>
                  {actions.map((a) => <option key={a} value={a}>{a}</option>)}
                </select>
                <button className="ghost danger" onClick={() => rmHook(i)}>删</button>
              </div>
              {isTool && (
                <input className="inp" placeholder="作用工具(逗号分隔,留空=所有)"
                  value={h.toolsText} onChange={(e) => updHook(i, { toolsText: e.target.value })} />
              )}
              {action === 'block' && (
                <input className="inp" placeholder="拒绝理由(回传给模型)"
                  value={h.reason} onChange={(e) => updHook(i, { reason: e.target.value })} />
              )}
              {action === 'inject' && (
                <input className="inp" placeholder="注入到用户消息前的上下文"
                  value={h.text} onChange={(e) => updHook(i, { text: e.target.value })} />
              )}
              {action === 'rewrite_input' && (
                <input className="inp mono" placeholder='改写入参 patch (JSON,如 {"timeout":5000})'
                  value={h.patchText} onChange={(e) => updHook(i, { patchText: e.target.value })} />
              )}
              {action === 'audit' && <p className="sub note">仅记录并上报命中,不拦截工具。</p>}
              {action === 'block' && <p className="sub note ok">命中即拒绝该工具,并把理由回传给模型。</p>}
              {action === 'rewrite_input' && <p className="sub note ok">改写入参后放行工具。</p>}
            </div>
          )
        })}
      </div>

      <details className="field adv-sdk">
        <summary>高级:SDK 直通配置 <span className="sub">默认全空 = 行为不变</span></summary>

        <div className="field">
          <label>备用模型 fallback <span className="sub">主模型失败时自动切</span></label>
          <select value={spec.fallback_model || ''} onChange={(e) => set({ fallback_model: e.target.value })}>
            <option value="">无</option>
            {(catalog.models || ['opus', 'sonnet', 'haiku']).map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
        </div>

        <div className="field">
          <label>技能 skills <span className="sub">逗号分隔;空=CLI 默认;all=全部</span></label>
          <input className="inp" placeholder="如 all 或 pdf, xlsx" value={spec.skills_text || ''} onChange={(e) => set({ skills_text: e.target.value })} />
        </div>

        <div className="field">
          <label>Beta 特性 betas <span className="sub">逗号分隔(1M 上下文请用上面的「上下文窗口」)</span></label>
          <input className="inp" placeholder="如 some-beta-flag" value={spec.betas_text || ''} onChange={(e) => set({ betas_text: e.target.value })} />
        </div>

        <div className="field">
          <label>预置子代理 agents <span className="sub">JSON 对象</span></label>
          <textarea className="ta mono" rows={4} placeholder='{"researcher":{"description":"调研","prompt":"你是调研子代理"}}'
            value={spec.agents_text || ''} onChange={(e) => set({ agents_text: e.target.value })} />
        </div>

        <div className="field">
          <label className="pick-row"><input type="checkbox" checked={!!spec.include_hook_events} onChange={(e) => set({ include_hook_events: e.target.checked })} /> <span>转发 hook 生命周期事件(可观测 CLI/用户配置的 hook)</span></label>
          <label className="pick-row"><input type="checkbox" checked={!!spec.strict_mcp_config} onChange={(e) => set({ strict_mcp_config: e.target.checked })} /> <span>严格 MCP:仅用本配置,忽略 CLI 自加载</span></label>
        </div>

        <div className="field">
          <label>预算上限 <span className="sub">美元;空=无限</span></label>
          <input className="inp" type="number" min="0" step="0.01" placeholder="如 5.00"
            value={spec.max_budget_usd ?? ''} onChange={(e) => set({ max_budget_usd: e.target.value === '' ? null : Math.max(0, Number(e.target.value) || 0) })} />
        </div>

        <div className="field">
          <label>用户标识 user <span className="sub">多租户场景</span></label>
          <input className="inp" value={spec.user || ''} onChange={(e) => set({ user: e.target.value })} />
        </div>

        <div className="field">
          <label>stdout 缓冲上限 <span className="sub">字节;空=默认</span></label>
          <input className="inp" type="number" min="0" placeholder="如 2000000"
            value={spec.max_buffer_size ?? ''} onChange={(e) => set({ max_buffer_size: e.target.value === '' ? null : Math.max(0, Number(e.target.value) || 0) })} />
        </div>

        <div className="field">
          <label>额外设置文件 settings <span className="sub">JSON 文件路径</span></label>
          <input className="inp" value={spec.settings || ''} onChange={(e) => set({ settings: e.target.value })} />
        </div>

        <div className="field">
          <label>输出格式 output_format <span className="sub">JSON schema · ⚠ 一般留空</span></label>
          <textarea className="ta mono" rows={3} placeholder='留空。设了会强制结构化输出,破坏流式对话'
            value={spec.output_format_text || ''} onChange={(e) => set({ output_format_text: e.target.value })} />
          <p className="sub note">⚠ 本工作台是流式对话;设 output_format 会让模型只产结构化 JSON、破坏正常对话,通常留空。</p>
        </div>
      </details>
    </>
  )
}
