import { useState } from 'react'
import SystemPromptField from './SystemPromptField.jsx'
import ConfigFields from './ConfigFields.jsx'

// 统一 Agent 配置面板(抽屉·纯壳)。模板库 / 会话编辑 / 新建 Agent 三处复用同一外壳:
//   头部插槽(header) + [系统提示 | 配置] 两页 Tab + 底部插槽(footer)。
// 三层:本组件是用户层,只受控编辑 UI 草稿(spec/setSpec),不做序列化(buildServerSpec)、不调 api。
//   提交/保存由各容器在 footer 里调业务层(App)。差异(模板名 / 会话标题+cwd / 选模板)由调用方注入,
//   面板对"模式"无感 —— 零 if 分支。
// 不点空白关闭(避免编辑中途误关),只能按「关闭」。
export default function AgentConfigPanel({ title, spec, setSpec, templates = [], catalog = {}, providers = [], header = null, footer = null, error = '', onClose }) {
  const [tab, setTab] = useState('prompt')
  return (
    <div className="drawer-backdrop">
      <aside className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <strong>{title}</strong>
          <button className="ghost" onClick={onClose}>关闭</button>
        </div>

        {header && <div className="drawer-header-slot">{header}</div>}

        <div className="drawer-tabs">
          <button className={'tab' + (tab === 'prompt' ? ' active' : '')} onClick={() => setTab('prompt')}>系统提示</button>
          <button className={'tab' + (tab === 'config' ? ' active' : '')} onClick={() => setTab('config')}>配置(权限/工具/MCP/Hooks)</button>
        </div>

        <div className="drawer-body">
          {tab === 'prompt'
            ? <SystemPromptField spec={spec} setSpec={setSpec} templates={templates} big />
            : <ConfigFields spec={spec} setSpec={setSpec} catalog={catalog} providers={providers} />}
        </div>

        <div className="drawer-foot">
          {error ? <span className="cfgerr">⚠ {error}</span> : <span className="sub" />}
          <span className="foot-actions">{footer}</span>
        </div>
      </aside>
    </div>
  )
}
