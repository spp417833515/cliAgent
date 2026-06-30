import { api } from './api.js'

// 系统提示词:模板选择(选中即拉全文填入)+ 可编辑。Home 与 Settings 共用。
// big=true → 大编辑区(Settings 大面板用;create-pane 用默认紧凑)。
export default function SystemPromptField({ spec, setSpec, templates, big = false }) {
  async function pick(name) {
    if (!name) {
      setSpec((s) => ({ ...s, template: '', system_prompt: '' }))
      return
    }
    try {
      const d = await api.systemPrompt(name)
      setSpec((s) => ({ ...s, template: name, system_prompt: d.text }))
    } catch {
      setSpec((s) => ({ ...s, template: name }))
    }
  }
  return (
    <div className="field">
      <label>系统提示词模板</label>
      <select value={spec.template} onChange={(e) => pick(e.target.value)}>
        <option value="">(自定义 / 留空)</option>
        {templates.map((t) => (
          <option key={t.name} value={t.name}>{t.name}</option>
        ))}
      </select>
      <textarea
        className={'ta mono' + (big ? ' ta-big' : '')}
        rows={big ? 20 : 4}
        value={spec.system_prompt}
        onChange={(e) => setSpec((s) => ({ ...s, system_prompt: e.target.value, template: '' }))}
        placeholder="留空 → 新建会话用默认模板《编码与协作公约》"
      />
    </div>
  )
}
