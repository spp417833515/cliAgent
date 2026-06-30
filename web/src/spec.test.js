import { describe, it, expect } from 'vitest'
import { buildServerSpec, serverSpecToUi, splitList } from './spec.js'

describe('spec.js (UI ↔ 后端 spec 纯逻辑)', () => {
  it('splitList 按逗号/空白切分', () => {
    expect(splitList('a, b  c\nd')).toEqual(['a', 'b', 'c', 'd'])
    expect(splitList('')).toEqual([])
  })

  it('buildServerSpec:tool_states → allow/deny', () => {
    const s = buildServerSpec({
      tool_states: { Read: 'allow', Bash: 'deny' }, custom_tools: '', mcp_text: '{}',
      hooks: [], system_prompt: 'x', permission_mode: '', setting_sources_mode: 'all',
    })
    expect(s.allowed_tools).toContain('Read')
    expect(s.disallowed_tools).toContain('Bash')
    expect(s.system_prompt).toBe('x')
  })

  it('buildServerSpec:非法 MCP JSON 抛错(UI 轻校验)', () => {
    expect(() => buildServerSpec({ tool_states: {}, custom_tools: '', mcp_text: '{ bad', hooks: [] })).toThrow()
  })

  it('round-trip:ui → server → ui 保留关键字段', () => {
    const ui = {
      cwd: '', template: '', system_prompt: 'P', permission_mode: 'plan',
      tool_states: { Read: 'allow', Bash: 'deny' }, custom_tools: '', mcp_text: '{}',
      hooks: [], setting_sources_mode: 'project', provider_id: 'pv_abc',
    }
    const back = serverSpecToUi(buildServerSpec(ui))
    expect(back.system_prompt).toBe('P')
    expect(back.permission_mode).toBe('plan')
    expect(back.setting_sources_mode).toBe('project')
    expect(back.tool_states.Read).toBe('allow')
    expect(back.tool_states.Bash).toBe('deny')
    expect(back.provider_id).toBe('pv_abc')         // provider_id 往返保留(引用,非 KEY)
  })

  it('provider_id 空 → 后端 null(reclaude 零配,不误传空串)', () => {
    expect(buildServerSpec({ tool_states: {}, custom_tools: '', mcp_text: '{}', hooks: [], provider_id: '' }).provider_id).toBe(null)
  })
})
