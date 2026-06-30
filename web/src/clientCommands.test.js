import { describe, it, expect } from 'vitest'
import { classifyInput, CLIENT_CMDS, CLIENT_CMD_LIST } from './clientCommands.js'

describe('classifyInput — 本地命令 vs 交给模型/服务端', () => {
  it('/resume、/new、/clear 等光秃本地命令 → local', () => {
    expect(classifyInput('/resume')).toMatchObject({ local: true, name: 'resume', action: 'switch' })
    expect(classifyInput('/new')).toMatchObject({ local: true, action: 'newmem' })
    expect(classifyInput('/clear')).toMatchObject({ local: true, action: 'newmem' })   // /clear = /new(开新空白记忆)
    expect(classifyInput('/help')).toMatchObject({ local: true, action: 'help' })
    expect(classifyInput('/doctor')).toMatchObject({ local: true, action: 'doctor' })
  })

  it('大小写 + 前后空白都规整', () => {
    expect(classifyInput('  /CLEAR  ')).toMatchObject({ local: true, action: 'newmem' })
  })

  it('服务端命令(/context、/usage)不被本地拦截 → 交给模型', () => {
    expect(classifyInput('/context')).toEqual({ local: false })
    expect(classifyInput('/usage')).toEqual({ local: false })
  })

  it('带参数的命令不当本地命令(交给模型/服务端)', () => {
    expect(classifyInput('/resume abc')).toEqual({ local: false })
    expect(classifyInput('/clear 全部')).toEqual({ local: false })
  })

  it('普通消息 / 空串 → 非本地', () => {
    expect(classifyInput('你好')).toEqual({ local: false })
    expect(classifyInput('')).toEqual({ local: false })
    expect(classifyInput(undefined)).toEqual({ local: false })
  })

  it('菜单清单里的每个 name 都在 CLIENT_CMDS 有动作', () => {
    for (const c of CLIENT_CMD_LIST) expect(CLIENT_CMDS[c.name]).toBeTruthy()
  })
})
