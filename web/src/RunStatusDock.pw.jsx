import { test, expect } from '@playwright/experimental-ct-react'
import RunStatusDock from './RunStatusDock.jsx'

test.use({ viewport: { width: 1000, height: 600 } })

const USAGE = { totalTokens: 1234, maxTokens: 200000, percentage: 1, model: 'opus',
  categories: [{ name: 'System prompt', tokens: 800 }, { name: 'Messages', tokens: 434 }] }

test('B 修复:点🧠是 dock 弹层(.rs-pop),不是新增聊天气泡', async ({ mount }) => {
  let clicks = 0
  const cmp = await mount(
    <RunStatusDock ctxTokens={1234} maxContext={200000} ctxUsage={USAGE} onCtxClick={() => { clicks++ }} />,
  )
  await expect(cmp.locator('.rs-pop')).toHaveCount(0)          // 初始无弹层
  await cmp.getByRole('button', { name: /🧠/ }).click()
  await expect(cmp.locator('.rs-pop')).toHaveCount(1)          // 出现弹层
  await expect(cmp.locator('.rs-pop')).toContainText('合计(精确')
  await expect(cmp.locator('.rs-pop')).toContainText('System prompt')
  expect(clicks).toBe(1)                                       // 点开时拉取了一次
})

test('B 修复:不再显示"主 Agent 执行中"', async ({ mount }) => {
  const cmp = await mount(<RunStatusDock ctxTokens={500} maxContext={200000} />)
  await expect(cmp).not.toContainText('主 Agent 执行中')
})

test('子代理/shell 各自胶囊;展开显示"正在用"+点停止回调 task_id', async ({ mount }) => {
  let stopped = null
  // 弹层向上展开(bottom:30px,适配底部输入框);CT 隔离里组件默认在顶部 → 弹层会在视口外。
  // 加 320px 顶部留白把 dock 下移,弹层落入视口(忠实还原真实的底部锚定),即可正常点击。
  const cmp = await mount(
    <div style={{ paddingTop: 320 }}>
      <RunStatusDock ctxTokens={500}        subagents={[{ task_id: 'a1', desc: '查资料', status: 'running', lastTool: 'WebSearch' }]}
        shells={[{ task_id: 's1', desc: 'sleep 40', status: 'running' }]}
        onStopTask={(id) => { stopped = id }} />
    </div>,
  )
  await expect(cmp.getByRole('button', { name: /子代理/ })).toBeVisible()
  await expect(cmp.getByRole('button', { name: /shell/ })).toBeVisible()
  await cmp.getByRole('button', { name: /子代理/ }).click()
  await expect(cmp.locator('.rs-pop')).toContainText('正在用 WebSearch')
  await cmp.locator('.rs-pop .rs-stop').first().click()
  expect(stopped).toBe('a1')
})

test('空闲零干扰:无上下文/任务时整条 dock 不渲染', async ({ mount }) => {
  const cmp = await mount(<RunStatusDock ctxTokens={0} />)
  await expect(cmp.locator('.runstat')).toHaveCount(0)
})

test('R-T 四项明细:运行胶囊显 ↑输入 ↓输出 ⚡命中 ✎创建', async ({ mount }) => {
  const running = { verb: '生成中', startedAt: 1000, tokensIn: 5000, tokensOut: 1200, cacheRead: 30000, cacheCreation: 800, toolFails: 0 }
  const cmp = await mount(<RunStatusDock ctxTokens={5000} ctxUsage={USAGE} running={running} now={2000} />)
  const pill = cmp.locator('.rs-pill.run')
  await expect(pill).toContainText('↑5.0k')      // 输入
  await expect(pill).toContainText('↓1.2k')      // 输出
  await expect(pill).toContainText('⚡30.0k')     // 缓存命中
  await expect(pill).toContainText('✎800')        // 缓存创建
})

test('压缩交还SDK:dock 弹层显「自动压缩(SDK 原生) 开 @ 阈值」', async ({ mount }) => {
  const U = { ...USAGE, isAutoCompactEnabled: true, autoCompactThreshold: 967000 }
  const cmp = await mount(<RunStatusDock ctxTokens={1234} ctxUsage={U} onCtxClick={() => {}} />)
  await cmp.getByRole('button', { name: /🧠/ }).click()
  await expect(cmp.locator('.rs-pop')).toContainText('自动压缩(SDK 原生)')
  await expect(cmp.locator('.rs-pop')).toContainText('开 @ 967.0k')
})

test('压缩交还SDK:autoCompactThreshold 缺省 → 只显开/关,不显 undefined(guard)', async ({ mount }) => {
  const U = { ...USAGE, isAutoCompactEnabled: false }   // 无 autoCompactThreshold(SDK NotRequired)
  const cmp = await mount(<RunStatusDock ctxTokens={1234} ctxUsage={U} onCtxClick={() => {}} />)
  await cmp.getByRole('button', { name: /🧠/ }).click()
  await expect(cmp.locator('.rs-pop')).toContainText('自动压缩(SDK 原生)')
  await expect(cmp.locator('.rs-pop')).not.toContainText('undefined')
})
