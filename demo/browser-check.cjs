// Real browser check; credentials stay in memory and never enter test artifacts.
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('../frontend/node_modules/playwright');

(async () => {
  const root = path.resolve(__dirname, '..');
  const state = JSON.parse(fs.readFileSync(path.join(__dirname, '.runtime.json'), 'utf8'));
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1100 } });
  const errors = [];
  page.on('pageerror', () => errors.push('browser-script-error'));
  try {
    await page.goto('http://127.0.0.1:5173', { waitUntil: 'networkidle' });
    await page.locator('#username').fill(state.admin_username);
    await page.locator('#password').fill(state.admin_password);
    await page.getByRole('button', { name: '进入工作台' }).click();
    await page.locator('.workspace').waitFor();
    await page.getByRole('button', { name: '新建分析' }).click();
    await page.locator('#question').fill('各品类销售额是多少？');
    await page.getByRole('button', { name: '开始分析' }).click();
    await page.locator('.report').waitFor({ timeout: 60000 });
    if (await page.locator('.report tbody tr').count() !== 4) throw new Error('Expected four sales groups');
    await page.getByText('规则分析 · 非大模型生成', { exact: true }).waitFor();
    await page.locator('canvas').first().waitFor();
    await page.screenshot({ path: path.join(root, 'demo/logs/browser-workbench.png'), fullPage: true });
    await page.reload({ waitUntil: 'networkidle' });
    await page.locator('.session-list .session-item').first().click();
    await page.locator('.report').waitFor({ timeout: 20000 });
    if (await page.locator('.report tbody tr').count() !== 4) throw new Error('Saved report not restored');
    if (errors.length) throw new Error('Browser script errors occurred');
    const result = { status: 'PASS', real_browser: 'Microsoft Edge', login: true, analysis: true, table_rows: 4, chart: true, explicit_rule_label: true, history_restored_after_reload: true, browser_errors: 0 };
    fs.writeFileSync(path.join(root, 'demo/logs/browser-result.json'), JSON.stringify(result, null, 2));
    console.log(JSON.stringify(result));
  } finally {
    await browser.close();
  }
})().catch(() => { console.error('Browser verification failed; no credentials printed.'); process.exitCode = 1; });
