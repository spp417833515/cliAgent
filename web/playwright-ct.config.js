import { defineConfig, devices } from '@playwright/experimental-ct-react'

// 组件级视觉测试(CT):隔离挂载显示组件,断 DOM/交互。文件名 *.pw.jsx,
// 与 vitest 的 *.test.js 互不干扰(vitest 只认 .test./.spec.)。
export default defineConfig({
  testDir: './src',
  testMatch: '**/*.pw.jsx',
  fullyParallel: true,
  use: {
    ctPort: 3100,
    trace: 'on-first-retry',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
})
