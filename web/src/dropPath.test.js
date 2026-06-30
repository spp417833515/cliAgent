import { describe, it, expect } from 'vitest'
import { extractDroppedPath } from './dropPath.js'

// 伪 dataTransfer:按类型给数据
const dt = (map) => ({ getData: (t) => map[t] || '' })

describe('extractDroppedPath — 从拖放数据取绝对路径', () => {
  it('Windows file:// URI → 去盘符前导斜杠', () => {
    expect(extractDroppedPath(dt({ 'text/uri-list': 'file:///C:/work/myproj' }))).toBe('C:/work/myproj')
  })
  it('URI 编码的中文/空格 → 解码', () => {
    expect(extractDroppedPath(dt({ 'text/uri-list': 'file:///D:/a%20b/%E9%A1%B9%E7%9B%AE' }))).toBe('D:/a b/项目')
  })
  it('POSIX file:// URI 保留前导斜杠', () => {
    expect(extractDroppedPath(dt({ 'text/uri-list': 'file:///home/u/p' }))).toBe('/home/u/p')
  })
  it('uri-list 跳过注释行', () => {
    expect(extractDroppedPath(dt({ 'text/uri-list': '# comment\r\nfile:///C:/x' }))).toBe('C:/x')
  })
  it('text/plain 明文绝对路径兜底', () => {
    expect(extractDroppedPath(dt({ 'text/plain': 'D:\\work\\proj' }))).toBe('D:\\work\\proj')
    expect(extractDroppedPath(dt({ 'text/plain': '/usr/local/x' }))).toBe('/usr/local/x')
  })
  it('拿不到路径(只有文件夹名 / 空)→ 空串', () => {
    expect(extractDroppedPath(dt({ 'text/plain': 'myfolder' }))).toBe('')
    expect(extractDroppedPath(dt({}))).toBe('')
    expect(extractDroppedPath(null)).toBe('')
  })
})
