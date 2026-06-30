import { useEffect, useState } from 'react'
import { api } from './api.js'

function baseName(d) {
  if (!d) return ''
  const p = d.replace(/[\\/]+$/, '').split(/[\\/]/)
  return p[p.length - 1] || d
}

// 文件树节点(懒展开:目录首次展开才拉子项)
function TreeNode({ cwd, entry, depth, onOpenFile }) {
  const [open, setOpen] = useState(false)
  const [children, setChildren] = useState(null)
  async function toggle() {
    if (!open && children === null) {
      try { const d = await api.files(cwd, entry.rel); setChildren(d.entries || []) } catch { setChildren([]) }
    }
    setOpen((v) => !v)
  }
  return (
    <div>
      <div className="tree-row" style={{ paddingLeft: 6 + depth * 14 }}
        onClick={() => (entry.dir ? toggle() : onOpenFile(entry))}>
        <span className="tree-ic">{entry.dir ? (open ? '📂' : '📁') : '📄'}</span>{entry.name}
      </div>
      {entry.dir && open && (children || []).map((c) => (
        <TreeNode key={c.rel} cwd={cwd} entry={c} depth={depth + 1} onOpenFile={onOpenFile} />
      ))}
    </div>
  )
}

function DiffPre({ text }) {
  return (
    <pre className="diff">
      {text.split('\n').map((l, i) => {
        const cls = (l.startsWith('+') && !l.startsWith('+++')) ? 'diff-add'
          : (l.startsWith('-') && !l.startsWith('---')) ? 'diff-del'
          : l.startsWith('@@') ? 'diff-hunk' : ''
        return <span key={i} className={cls}>{l}{'\n'}</span>
      })}
    </pre>
  )
}

// 项目文件面板(顶栏 📁 文件):TAB 文件树 / 改动(git diff 真磁盘改动,含 Bash 改的)。只读。
export default function FilesPanel({ cwd, onClose }) {
  const [tab, setTab] = useState('tree')
  const [root, setRoot] = useState([])
  const [viewing, setViewing] = useState(null)   // {path, content, truncated}
  const [diff, setDiff] = useState(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    api.files(cwd, '').then((d) => setRoot(d.entries || [])).catch((e) => setErr(String(e.message || e)))
  }, [cwd])

  function loadDiff() {
    setDiff(null)
    api.gitDiff(cwd).then(setDiff).catch((e) => setErr(String(e.message || e)))
  }
  async function openFile(entry) {
    setErr('')
    try { setViewing(await api.fileRead(cwd, entry.rel)) } catch (e) { setErr(String(e.message || e)) }
  }

  return (
    <div className="drawer-backdrop">{/* 不点空白关闭 */}
      <aside className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <strong>项目文件 <span className="sub">{baseName(cwd)}</span></strong>
          <button className="ghost" onClick={onClose}>关闭</button>
        </div>
        <div className="panel-tabs">
          <button className={'ptab' + (tab === 'tree' ? ' active' : '')} onClick={() => { setTab('tree'); setViewing(null) }}>文件树</button>
          <button className={'ptab' + (tab === 'diff' ? ' active' : '')} onClick={() => { setTab('diff'); setViewing(null); loadDiff() }}>改动(git diff)</button>
        </div>
        <div className="drawer-body">
          {err && <div className="banner err">⚠ {err}</div>}
          {viewing ? (
            <div className="file-view">
              <div className="row-head">
                <button className="ghost" onClick={() => setViewing(null)}>← 返回</button>
                <span className="sub">{viewing.path}{viewing.truncated ? ' · 已截断(文件过大)' : ''}</span>
              </div>
              <pre className="file-pre">{viewing.content}</pre>
            </div>
          ) : tab === 'tree' ? (
            <div className="file-tree">
              {root.length === 0 && <p className="sub">空目录或加载失败。</p>}
              {root.map((e) => <TreeNode key={e.rel} cwd={cwd} entry={e} depth={0} onOpenFile={openFile} />)}
            </div>
          ) : (
            <div className="git-diff-view">
              {diff === null ? <p className="sub">加载中…</p>
                : !diff.git ? <p className="sub">该项目不是 git 仓库,无法显示真实磁盘 diff。(可在项目里 <code>git init</code> 后查看未提交改动)</p>
                  : (
                    <>
                      {diff.error && <div className="banner err">⚠ {diff.error}</div>}
                      {diff.status ? <pre className="git-status">{diff.status}</pre> : null}
                      {diff.diff ? <DiffPre text={diff.diff} /> : <p className="sub">没有未提交的改动(工作区干净)。</p>}
                    </>
                  )}
            </div>
          )}
        </div>
        <div className="drawer-foot">
          <span className="sub">只读视图。改动 = git 未提交差异(含 Bash/外部工具改的真实磁盘变化)。</span>
        </div>
      </aside>
    </div>
  )
}
