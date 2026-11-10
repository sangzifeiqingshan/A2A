// Render the architecture SVG to a high-resolution PNG for embedding in the docx.
const { chromium } = require('D:/A2A/frontend/node_modules/playwright')
const fs = require('node:fs')
const path = require('node:path')

;(async () => {
  const svg = fs.readFileSync('D:/A2A/demo/architecture.svg', 'utf8')
  const html = `<!doctype html><html><head><meta charset="utf-8">
  <style>body{margin:0;background:#fff}</style></head><body>${svg}</body></html>`
  const browser = await chromium.launch({ channel: 'msedge', headless: true })
  const page = await browser.newPage({ viewport: { width: 1240, height: 860 }, deviceScaleFactor: 2 })
  await page.setContent(html, { waitUntil: 'load' })
  await page.waitForTimeout(300)
  await page.screenshot({ path: 'D:/A2A/demo/architecture.png', fullPage: true })
  console.log('png ok', fs.statSync('D:/A2A/demo/architecture.png').size)
  await browser.close()
})().catch(err => {
  console.error('render failed', String(err).slice(0, 200))
  process.exitCode = 1
})
