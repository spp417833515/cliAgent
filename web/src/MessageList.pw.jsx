import { test, expect } from '@playwright/experimental-ct-react'
import MessageList from './MessageList.jsx'

test.use({ viewport: { width: 800, height: 600 } })

// R-V/V1:流式但 content&thinking 皆空(代理思考静默窗口)→ 气泡内显"● 动词… 用时",非裸光标。
test('R-V V1:流式空气泡显占位(● 处理中… 用时),非裸光标', async ({ mount }) => {
  const msgs = [{ _id: 's1', role: 'assistant', content: '', thinking: '', tools: [], streaming: true, startedAt: 1000 }]
  const cmp = await mount(<MessageList messages={msgs} visibleCount={80} now={6000} />)
  await expect(cmp.locator('.stream-ph')).toHaveCount(1)            // 占位出现
  await expect(cmp.locator('.stream-ph')).toContainText('处理中')   // streamVerb 皆空 → 处理中
  await expect(cmp.locator('.stream-ph')).toContainText('5s')       // 用时 = (6000-1000)/1000
  await expect(cmp.locator('.cursor')).toHaveCount(0)              // 不再是孤零零裸光标
})

test('R-V:有内容时显 markdown + 光标,不显占位', async ({ mount }) => {
  const msgs = [{ _id: 's2', role: 'assistant', content: 'hello', thinking: '', tools: [], streaming: true, startedAt: 1000 }]
  const cmp = await mount(<MessageList messages={msgs} visibleCount={80} now={6000} />)
  await expect(cmp.locator('.stream-ph')).toHaveCount(0)           // 有内容不显占位
  await expect(cmp.locator('.content.md')).toContainText('hello')
  await expect(cmp.locator('.cursor')).toHaveCount(1)             // 流式光标在
})
