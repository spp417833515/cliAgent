import { useEffect, useState } from 'react'
import { api } from './api.js'

// 应用内目录浏览器:点选一个文件夹(替代原生系统对话框 —— 后台服务起的子进程在 Windows 抢不到前台、
// Linux 无图形又用不了)。完全在浏览器里完成, 跨平台可靠。
//   start:打开时定位到的目录(为空=后端默认主目录)
//   onPick(absPath):用户点「选择此目录」→ 回填路径   onClose():取消
export default function DirBrowser({ start, onPick, onClose }) {
  const [data, setData] = useState(null)   // { path, parent, dirs:[{name,path}], roots:[{name,path}] }
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(false)

  async function go(path) {
    setLoading(true); setErr('')
    try {
      setData(await api.browse(path || ''))
    } catch (e) { setErr(String(e.message || e)) }
    finally { setLoading(false) }
  }
  useEffect(() => { go(start || '') }, [])   // 首开定位到当前输入路径(或主目录)

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal dirbrowser" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <strong>选择项目目录 <span className="sub">单击进入文件夹, 选好后点「选择此目录」</span></strong>
          <button className="ghost" onClick={onClose}>取消</button>
        </div>

        <div className="db-roots">
          {(data?.roots || []).map((r) => (
            <button key={r.path} className="chip" onClick={() => go(r.path)} title={r.path}>{r.name}</button>
          ))}
        </div>

        <div className="db-cur">
          <button className="ghost" disabled={!data?.parent || loading} onClick={() => go(data.parent)}>⬆ 上级</button>
          <span className="db-path" title={data?.path}>{loading ? '加载中…' : (data?.path || '…')}</span>
        </div>

        <div className="db-list">
          {!loading && data && data.dirs.length === 0 && <div className="db-empty">(无子目录, 可直接选择当前目录)</div>}
          {!loading && data && data.dirs.map((d) => (
            <button key={d.path} className="db-item" onClick={() => go(d.path)} title={d.path}>
              📁 {d.name}
            </button>
          ))}
        </div>

        {err && <div className="banner err">⚠ {err}</div>}

        <div className="modal-foot db-foot">
          <span className="sub" title={data?.path}>将选中:{data?.path || '—'}</span>
          <button className="send" disabled={!data?.path || loading} onClick={() => onPick(data.path)}>选择此目录</button>
        </div>
      </div>
    </div>
  )
}
