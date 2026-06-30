import { useState } from 'react'
import { defaultUiSpec, serverSpecToUi } from './spec.js'
import AgentConfigPanel from './AgentConfigPanel.jsx'

// Agent 模板库(主页全局设置):全量 spec 蓝图的 总览 + 新建 + 编辑 + 删除。
// 编辑态复用统一面板 AgentConfigPanel(与会话配置同一套 UI)。提交传 UI 草稿给 onSave
// (build 在 App 业务层收口),本组件不 build、不调 api。
export default function TemplatePanel({ templates = [], catalog = {}, systemPrompts = [], providers = [], onSave, onDelete, onClose }) {
  const [editing, setEditing] = useState(null)   // null=列表 | 'new' | <模板名>
  const [name, setName] = useState('')
  const [spec, setSpec] = useState(defaultUiSpec)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  function startNew() { setEditing('new'); setName(''); setSpec(defaultUiSpec()); setErr('') }
  function startEdit(t) { setEditing(t.name); setName(t.name); setSpec(serverSpecToUi(t.spec || {})); setErr('') }

  async function save() {
    const nm = name.trim()
    if (!nm) { setErr('请填写模板名'); return }
    setBusy(true); setErr('')
    try {
      await onSave(nm, spec)   // 传 UI 草稿;build 在 App 业务层
      setEditing(null)
    } catch (e) {
      setErr(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }
  async function remove(nm) {
    if (!window.confirm(`删除 Agent 模板「${nm}」?(已建会话不受影响)`)) return
    try { await onDelete(nm) } catch (e) { setErr('删除失败:' + String(e.message || e)) }
  }

  // 编辑态:统一配置面板(与会话配置同一套壳)
  if (editing !== null) {
    return (
      <AgentConfigPanel
        title={<>{editing === 'new' ? '新建 Agent 模板' : '编辑 Agent 模板'} <span className="sub">全量 spec 蓝图 · 新建会话时拷用</span></>}
        spec={spec} setSpec={setSpec}
        templates={systemPrompts} catalog={catalog} providers={providers}
        error={err}
        header={
          <label className="fld">
            <span>模板名 {editing !== 'new' && <span className="sub">(同名保存 = 覆盖)</span>}</span>
            <input className="inp" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如:代码审查 Agent" />
          </label>
        }
        footer={
          <>
            <button className="ghost" onClick={() => setEditing(null)}>返回列表</button>
            <button className="send" onClick={save} disabled={busy}>{busy ? '保存中…' : '保存模板'}</button>
          </>
        }
        onClose={onClose}
      />
    )
  }

  // 列表态
  return (
    <div className="drawer-backdrop">
      <aside className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <strong>Agent 模板库 <span className="sub">全量 spec 蓝图 · 新建会话时拷用</span></strong>
          <button className="ghost" onClick={onClose}>关闭</button>
        </div>
        <div className="drawer-body">
          {err && <div className="banner err">⚠ {err}</div>}
          <button className="new-session" onClick={startNew}>＋ 新建模板</button>
          {templates.length === 0 && <p className="sub" style={{ marginTop: 10 }}>还没有模板。点「＋ 新建模板」创建, 或在项目内「新建 Agent」配置好后「存为模板」。</p>}
          {templates.map((t) => (
            <div className="prov-row" key={t.name}>
              <div className="prov-info">
                <span className="prov-name">{t.name}</span>
                <span className="sub prov-sub">
                  {(t.spec && t.spec.model) || '默认模型'} · {(t.spec && t.spec.provider_id) ? '渠道 ' + t.spec.provider_id : 'reclaude'}
                </span>
              </div>
              <button className="ghost" onClick={() => startEdit(t)}>编辑</button>
              <button className="ghost danger" onClick={() => remove(t.name)}>删</button>
            </div>
          ))}
        </div>
        <div className="drawer-foot">
          <span className="sub">模板存 data/templates/;不含 KEY(provider 按引用)。</span>
        </div>
      </aside>
    </div>
  )
}
