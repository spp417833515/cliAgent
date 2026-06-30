import { test, expect } from '@playwright/experimental-ct-react'
import Composer from './Composer.jsx'

test.use({ viewport: { width: 1000, height: 600 } })

const session = { spec: { provider_id: '', permission_mode: 'default', effort: '', model: '' } }
const noop = () => {}
const props = {
  session, cwd: 'x', busy: false, stopping: false, ctxTokens: 1234,
  catalog: { models: ['opus'], permission_modes: ['default'], effort_levels: ['low'] }, providers: [],
  onSend: noop, onStop: noop, onStopTask: noop, onCtxClick: noop, onLoadMcp: noop,
  onReconnectMcp: noop, onToggleMcp: noop, onSetProvider: noop, onSetPerm: noop,
  onSetEffort: noop, onSetModel: noop, onManageProviders: noop,
}

test('A 排版:dock 与 pills 同一行(.composer-bar 内含 .runstat,非单独一行)', async ({ mount }) => {
  const cmp = await mount(<Composer {...props} />)
  await expect(cmp.locator('.composer-bar .runstat')).toHaveCount(1)   // dock 在 pills 行内
  await expect(cmp.locator('.composer-bar .pill')).not.toHaveCount(0)  // 渠道/权限/思考/模型 pills 仍在
})

test('A 排版:输入框 + dock 一行,无重复的独立状态行', async ({ mount }) => {
  const cmp = await mount(<Composer {...props} />)
  // 整个 composer 内只有一个 .runstat(没有"两行")
  await expect(cmp.locator('.runstat')).toHaveCount(1)
  // 输入区存在
  await expect(cmp.locator('.composer-input-row textarea')).toBeVisible()
})
