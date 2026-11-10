// Capture the audit panel for visual review. Not a pass/fail gate.
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require('D:/A2A/frontend/node_modules/playwright')

;(async () => {
  const state = JSON.parse(fs.readFileSync('D:/A2A/demo/.runtime.json', 'utf8'))
  const browser = await chromium.launch({ channel: 'msedge', headless: true })
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } })
  await page.goto('http://127.0.0.1:5173', { waitUntil: 'networkidle' })
  await page.locator('#username').fill(state.admin_username)
  await page.locator('#password').fill(state.admin_password)
  await page.getByRole('button', { name: '进入工作台' }).click()
  await page.locator('.workspace').waitFor()
  await page.getByRole('button', { name: /操作记录/ }).click()
  await page.locator('.audit-panel .audit-list li').first().waitFor({ timeout: 15000 })
  await page.waitForTimeout(400)
  await page.screenshot({ path: path.join('D:/A2A/demo/logs', 'audit-panel.png') })
  console.log('shot-ok')
  await browser.close()
})().catch(error => {
  console.error('shot failed', String(error).slice(0, 120))
  process.exitCode = 1
})
