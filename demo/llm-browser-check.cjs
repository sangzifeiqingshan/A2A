// Real UI verification. No HAR, trace, credential screenshot or route mock.
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('../frontend/node_modules/playwright');

(async () => {
  const stamp = new Date().toISOString().replace(/[:.]/g, '-');
  const output = path.join(__dirname, 'logs', `llm-browser-${stamp}`);
  const state = JSON.parse(fs.readFileSync(path.join(__dirname, '.runtime.json'), 'utf8'));
  const expected = process.argv.includes('--llm') ? 'LLM_MODE' : 'RULE_FALLBACK_MODE';
  const restoreIndex = process.argv.indexOf('--restore');
  const restoreId = restoreIndex >= 0 ? process.argv[restoreIndex + 1] : null;
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1100 } });
  const errors = [];
  page.on('pageerror', () => errors.push('script-error'));
  const receipt = { status: 'BLOCKED', expected_mode: expected, mock: false, started_utc: new Date().toISOString() };
  page.on('response', async response => {
    if (response.request().method() !== 'POST' || !/\/sessions\/[^/]+\/messages$/.test(response.url())) return;
    try {
      const task = await response.json();
      receipt.task_id = task.task_id;
      receipt.session_id = task.session_id;
      receipt.task_status = task.status;
      receipt.error_code = task.error_code;
      receipt.actual_mode = task.report?.content?.provenance?.mode;
      receipt.model_calls = task.report?.content?.provenance?.model_calls;
      receipt.fallback_reason = task.report?.content?.provenance?.fallback_reason;
    } catch { /* no response body output */ }
  });
  let stage = 'login';
  try {
    await page.goto('http://127.0.0.1:5173', { waitUntil: 'networkidle' });
    await page.locator('#username').fill(state.admin_username);
    await page.locator('#password').fill(state.admin_password);
    await page.getByRole('button', { name: '进入工作台' }).click();
    await page.locator('.workspace').waitFor();
    stage = 'analysis';
    let sessionIndex = 0;
    if (restoreId) {
      sessionIndex = await page.evaluate(async id => {
        const token = sessionStorage.getItem('datainsight.access_token');
        const response = await fetch('/api/v1/sessions', { headers: { Authorization: `Bearer ${token}` } });
        const data = await response.json();
        return data.items.findIndex(item => item.id === id);
      }, restoreId);
      if (sessionIndex < 0) throw new Error('Saved session not found');
      await page.locator('.session-list .session-item').nth(sessionIndex).click();
    } else {
      await page.getByRole('button', { name: '新建分析' }).click();
      const question = expected === 'LLM_MODE' ? '分析最近六个月的销售趋势，找出表现最好的产品，并分析退款情况。' : '各品类销售额是多少？';
      await page.locator('#question').fill(question);
      await page.getByRole('button', { name: '开始分析' }).click();
    }
    await Promise.race([
      page.locator('.report').waitFor({ timeout: 130000 }),
      page.locator('.workspace-error').waitFor({ timeout: 130000 }).then(() => { throw new Error('Analysis task failed'); }),
    ]);
    stage = 'report';
    const report = page.locator('.report').first();
    const badges = await report.locator('.badge').allTextContents();
    if (!badges.some(value => value.includes(expected))) throw new Error('Mode mismatch');
    if (await report.locator('tbody tr').count() === 0) throw new Error('No real rows');
    await page.locator('canvas').first().waitFor();
    await page.screenshot({ path: `${output}.png`, fullPage: true });
    const rows = await report.locator('tbody tr').count();
    await page.reload({ waitUntil: 'networkidle' });
    stage = 'restore';
    await page.locator('.session-list .session-item').nth(sessionIndex).click();
    await page.locator('.report').waitFor({ timeout: 20000 });
    if (await page.locator('.report tbody tr').count() !== rows) throw new Error('History lost');
    if (errors.length) throw new Error('Page script error');
    Object.assign(receipt, { status: 'PASS', real_browser: 'Edge', login: true, rows, chart: true, mode_label: expected, restored_after_reload: true, browser_errors: 0, saved_session_id: restoreId });
  } catch {
    receipt.failure = 'UI_CHECK_FAILED';
    receipt.failure_stage = stage;
  } finally {
    receipt.finished_utc = new Date().toISOString();
    fs.writeFileSync(`${output}.json`, JSON.stringify(receipt, null, 2));
    console.log(JSON.stringify({ ...receipt, evidence: `${output}.json` }));
    await browser.close();
  }
  if (receipt.status !== 'PASS') process.exitCode = 1;
})().catch(() => { console.error('Browser check failed; credentials not printed.'); process.exitCode = 1; });
