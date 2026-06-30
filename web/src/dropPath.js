// 逻辑层(纯函数):从拖放的 dataTransfer 尽力解析出"绝对路径"。无 React、可单测。
// 浏览器安全限制:拖文件夹拿不到绝对路径;但从资源管理器拖拽常带 text/uri-list 或 text/plain 的 file:// URI。
// file:///C:/a/b → C:/a/b(Windows 去掉盘符前导 /);file:///home/u/p → /home/u/p。取不到返回 ''。

function uriToPath(line) {
  let s = (line || '').trim()
  if (!s || s.startsWith('#')) return ''
  if (s.startsWith('file://')) {
    s = s.slice('file://'.length)
    // file://host/path 情况少见;file:///path → 去掉前导主机段后剩 /path
    if (s.startsWith('/') === false && s.includes('/')) s = '/' + s.split('/').slice(1).join('/')
    try { s = decodeURIComponent(s) } catch { /* 已是明文 */ }
    // Windows: /C:/a → C:/a
    if (/^\/[a-zA-Z]:[\\/]/.test(s)) s = s.slice(1)
    return s
  }
  // 已是绝对路径(C:\… 或 /…)
  if (/^[a-zA-Z]:[\\/]/.test(s) || s.startsWith('/')) {
    try { return decodeURIComponent(s) } catch { return s }
  }
  return ''
}

export function extractDroppedPath(dt) {
  if (!dt) return ''
  for (const type of ['text/uri-list', 'text/plain']) {
    let raw = ''
    try { raw = dt.getData(type) } catch { raw = '' }
    if (!raw) continue
    for (const line of raw.split(/[\r\n]+/)) {
      const p = uriToPath(line)
      if (p) return p
    }
  }
  return ''
}
