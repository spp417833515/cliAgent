// UI 侧的配置对象 + UI→后端 AgentSpec 的转换(Home 建会话 / ChatView 重配 共用)。

export function defaultUiSpec() {
  return {
    cwd: '',
    template: '编码与协作公约',
    system_prompt: '', // 模板解析后的文本 / 自定义;空 → 后端用默认模板
    permission_mode: '',
    tool_states: {}, // name -> 'allow' | 'deny'
    custom_tools: '',
    mcp_text: '{}',
    hooks: [], // {event, action, toolsText, reason, text, patchText}
    setting_sources_mode: 'all',
    provider_id: '', // 引用 data/providers/<id>(空 = reclaude 零配)
    mcp_refs: [], // 继承的全局 MCP 名字列表(建会话时导入项目 .mcp.json)
    context_1m: false, // 1M 上下文窗口(reclaude 官方模型加 [1m])
    // ---- SDK 直通配置(Wave5;默认全空/false = 行为不变)----
    fallback_model: '', // 主模型失败时备用
    skills_text: '', // 技能精选(逗号分隔;空=CLI 默认;all=全部)
    betas_text: '', // Beta 特性(逗号分隔)
    agents_text: '', // 预置子代理(JSON 对象)
    include_hook_events: false, // hook 生命周期可观测
    strict_mcp_config: false, // 仅用本配置 MCP
    max_budget_usd: null, // 美元预算上限
    output_format_text: '', // 结构化输出 schema(JSON;边界:破坏流式对话)
    user: '', // 用户标识
    max_buffer_size: null, // CLI stdout 缓冲上限(字节)
    settings: '', // 额外设置 JSON 文件路径
  }
}

export function splitList(s) {
  return (s || '').split(/[,\s]+/).map((x) => x.trim()).filter(Boolean)
}

// 后端 AgentSpec(slot.spec)→ UI 配置对象(给 ⚙ 重配表单预填,持久参数可见可改)
export function serverSpecToUi(s) {
  s = s || {}
  const tool_states = {}
  for (const t of s.allowed_tools || []) tool_states[t] = 'allow'
  for (const t of s.disallowed_tools || []) tool_states[t] = 'deny'
  return {
    cwd: s.cwd || '',
    template: '',
    system_prompt: s.system_prompt || '',
    permission_mode: s.permission_mode || '',
    tool_states,
    custom_tools: '',
    mcp_text: JSON.stringify(s.mcp_servers || {}, null, 2),
    hooks: (s.hooks || []).map((h) => ({
      event: h.event,
      action: h.action,
      toolsText: (h.tools || []).join(' '),
      reason: h.reason || '',
      text: h.text || '',
      patchText: h.patch && Object.keys(h.patch).length ? JSON.stringify(h.patch, null, 2) : '',
    })),
    setting_sources_mode: s.setting_sources_mode || 'all',
    provider_id: s.provider_id || '',
    mcp_refs: s.mcp_refs || [],
    context_1m: !!s.context_1m,
    fallback_model: s.fallback_model || '',
    skills_text: (s.skills || []).join(', '),
    betas_text: (s.betas || []).join(', '),
    agents_text: (s.agents && Object.keys(s.agents).length) ? JSON.stringify(s.agents, null, 2) : '',
    include_hook_events: !!s.include_hook_events,
    strict_mcp_config: !!s.strict_mcp_config,
    max_budget_usd: (s.max_budget_usd ?? null),
    output_format_text: s.output_format ? JSON.stringify(s.output_format, null, 2) : '',
    user: s.user || '',
    max_buffer_size: (s.max_buffer_size ?? null),
    settings: s.settings || '',
  }
}

// hook 命中条语义标签:明确区分「拦截」与「仅观测」
export const HOOK_LABEL = {
  block: '已拦截',
  audit: '仅记录(不拦截)',
  inject: '已注入',
  rewrite_input: '已改写入参',
}

// UI spec → 后端 spec(可能抛错:JSON 非法)
export function buildServerSpec(ui) {
  const allowed = []
  const disallowed = []
  for (const [name, st] of Object.entries(ui.tool_states)) {
    if (st === 'allow') allowed.push(name)
    else if (st === 'deny') disallowed.push(name)
  }
  for (const t of splitList(ui.custom_tools)) {
    if (disallowed.includes(t) || allowed.includes(t)) continue
    allowed.push(t)
  }

  let mcp = {}
  if ((ui.mcp_text || '').trim()) {
    try {
      mcp = JSON.parse(ui.mcp_text)
    } catch (e) {
      throw new Error('MCP JSON 解析失败:' + e.message)
    }
    if (mcp === null || typeof mcp !== 'object' || Array.isArray(mcp))
      throw new Error('MCP 必须是 JSON 对象')
  }

  const hooks = ui.hooks.map((h, i) => {
    const rule = {
      event: h.event,
      action: h.action,
      tools: splitList(h.toolsText),
      reason: h.reason || '',
      text: h.text || '',
      patch: {},
    }
    if (h.action === 'rewrite_input' && (h.patchText || '').trim()) {
      let p
      try {
        p = JSON.parse(h.patchText)
      } catch (e) {
        throw new Error(`规则 #${i + 1} 的 patch JSON 非法:` + e.message)
      }
      if (p === null || typeof p !== 'object' || Array.isArray(p))
        throw new Error(`规则 #${i + 1} 的 patch 必须是 JSON 对象`)
      rule.patch = p
    }
    return rule
  })

  // SDK 直通:预置子代理 / 输出格式 是 JSON(非法即抛,UI 轻校验)
  let agents = {}
  if ((ui.agents_text || '').trim()) {
    try { agents = JSON.parse(ui.agents_text) } catch (e) { throw new Error('预置子代理 JSON 解析失败:' + e.message) }
    if (agents === null || typeof agents !== 'object' || Array.isArray(agents)) throw new Error('预置子代理必须是 JSON 对象')
  }
  let output_format = null
  if ((ui.output_format_text || '').trim()) {
    try { output_format = JSON.parse(ui.output_format_text) } catch (e) { throw new Error('输出格式 JSON 解析失败:' + e.message) }
  }
  const skills = splitList(ui.skills_text)

  return {
    cwd: ui.cwd || null,
    system_prompt: ui.system_prompt || '',
    permission_mode: ui.permission_mode || null,
    allowed_tools: allowed,
    disallowed_tools: disallowed,
    mcp_servers: mcp,
    hooks,
    setting_sources_mode: ui.setting_sources_mode || 'all',
    provider_id: ui.provider_id || null,
    mcp_refs: ui.mcp_refs || [],
    context_1m: !!ui.context_1m,
    // ---- SDK 直通配置(Wave5)----
    fallback_model: ui.fallback_model || null,
    skills: skills.length ? skills : null,
    betas: splitList(ui.betas_text),
    agents,
    include_hook_events: !!ui.include_hook_events,
    strict_mcp_config: !!ui.strict_mcp_config,
    max_budget_usd: (ui.max_budget_usd === '' || ui.max_budget_usd == null) ? null : Number(ui.max_budget_usd),
    output_format,
    user: ui.user || null,
    max_buffer_size: (ui.max_buffer_size === '' || ui.max_buffer_size == null) ? null : Number(ui.max_buffer_size),
    settings: ui.settings || null,
  }
}
