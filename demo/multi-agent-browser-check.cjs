// Real UI verification for the multi-Agent workspace. No mocks, no credentials in output.
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('../frontend/node_modules/playwright');

const QUESTION = '分析最近半年各品类与产品的销售表现，指出最值得加推的产品，并说明退款金额和退款金额率。';

(async () => {
  const stamp = new Date().toISOString().replace(/[:.]/g, '-');
  const output = path.join(__dirname, 'logs', `multi-agent-browser-${stamp}`);
  const state = JSON.parse(fs.readFileSync(path.join(__dirname, '.runtime.json'), 'utf8'));
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1200 } });
  const errors = [];
  page.on('pageerror', () => errors.push('script-error'));
  const receipt = { status: 'BLOCKED', mock: false, started_utc: new Date().toISOString() };
  let stage = 'login';
  try {
    await page.goto('http://127.0.0.1:5173', { waitUntil: 'networkidle' });
    await page.locator('#username').fill(state.admin_username);
    await page.locator('#password').fill(state.admin_password);
    await page.getByRole('button', { name: '进入工作台' }).click();
    await page.locator('.workspace').waitFor();
    stage = 'agents';
    await page.locator('.agent-item').first().waitFor({ timeout: 15000 });
    const agentsOnline = await page.locator('.agent-item:not(.offline)').count();
    stage = 'analysis';
    await page.getByRole('button', { name: '新建分析' }).click();
    await page.locator('#question').fill(process.argv.includes('--followup') ? '最近半年产品销售排行前三名是哪些？' : QUESTION);
    await page.getByRole('button', { name: '开始分析' }).click();
    await Promise.race([
      page.locator('.report').waitFor({ timeout: 300000 }),
      page.locator('.workspace-error').waitFor({ timeout: 300000 }).then(() => { throw new Error('Analysis failed'); }),
    ]);
    if (process.argv.includes('--followup')) {
      stage = 'followup';
      await page.locator('#question').fill('那退款呢？');
      await page.getByRole('button', { name: '开始分析' }).click();
      await page.waitForFunction(() => document.querySelectorAll('.report').length >= 2, null, { timeout: 300000 });
      const second = page.locator('.report').nth(1);
      const followupBadge = await second.locator('.badge.followup').textContent();
      if (!followupBadge || !followupBadge.includes('承接上文')) throw new Error('Follow-up badge missing');
      receipt.followup_badge = followupBadge.trim();
      receipt.reports_in_session = await page.locator('.report').count();
    }
    stage = 'report';
    const report = page.locator('.report').first();
    const badges = await report.locator('.badge').allTextContents();
    const agentCards = await report.locator('.agent-card').count();
    const metricCards = await report.locator('.metric-card').count();
    const rows = await report.locator('tbody tr').count();
    const charts = await page.locator('canvas').count();
    const modeBadge = badges.find(value => value.includes('MULTI_AGENT')) ?? '';
    if (!modeBadge) throw new Error('Mode mismatch');
    const minAgents = process.argv.includes('--followup') ? 1 : 2;
    if (agentCards < minAgents) throw new Error('Agent panel missing');
    if (metricCards < (process.argv.includes('--followup') ? 2 : 4)) throw new Error('Metric cards missing');
    if (rows === 0) throw new Error('No real rows');
    if (charts === 0) throw new Error('No chart');
    const sessionId = await page.evaluate(async () => {
      const token = sessionStorage.getItem('datainsight.access_token');
      const response = await fetch('/api/v1/sessions', { headers: { Authorization: `Bearer ${token}` } });
      const data = await response.json();
      return data.items[0]?.id ?? null;
    });
    await page.screenshot({ path: `${output}.png`, fullPage: true });
    if (process.argv.includes('--audit')) {
      stage = 'audit';
      await page.getByRole('button', { name: /操作记录/ }).click();
      await page.locator('.audit-panel .audit-list li').first().waitFor({ timeout: 15000 });
      const rows = await page.locator('.audit-panel .audit-list li').count();
      const firstText = (await page.locator('.audit-panel .audit-list li').first().innerText()).replace(/\s+/g, ' ').trim();
      if (rows < 1) throw new Error('Audit list empty');
      receipt.audit_rows = rows;
      receipt.audit_first = firstText.slice(0, 120);
      await page.locator('.audit-close').click();
      receipt.audit_closed = true;
    }

    stage = 'restore';
    const sessionIndex = await page.evaluate(async id => {
      const token = sessionStorage.getItem('datainsight.access_token');
      const response = await fetch('/api/v1/sessions', { headers: { Authorization: `Bearer ${token}` } });
      const data = await response.json();
      return data.items.findIndex(item => item.id === id);
    }, sessionId);
    await page.reload({ waitUntil: 'networkidle' });
    await page.locator('.session-list .session-item').nth(Math.max(0, sessionIndex)).click();
    await page.locator('.report').first().waitFor({ timeout: 30000 });
    const expectedReports = process.argv.includes('--followup') ? 2 : 1;
    if (await page.locator('.report').count() !== expectedReports) throw new Error('History lost');
    const firstReport = page.locator('.report').first();
    if (await firstReport.locator('.agent-card').count() !== agentCards) throw new Error('Agent panel lost');
    if (await firstReport.locator('.metric-card').count() !== metricCards) throw new Error('Metrics lost');
    if (errors.length) throw new Error('Page script error');
    Object.assign(receipt, {
      status: 'PASS', real_browser: 'Edge', login: true, agents_online: agentsOnline,
      agent_cards: agentCards, metric_cards: metricCards, rows, charts,
      mode_label: modeBadge, mode_is_llm: modeBadge.includes('LLM'),
      restored_after_reload: true,
      browser_errors: 0, session_id: sessionId,
    });
  } catch (error) {
    receipt.failure = 'UI_CHECK_FAILED';
    receipt.failure_stage = stage;
    receipt.failure_reason = String(error && error.message ? error.message : error).slice(0, 200);
    try { await page.screenshot({ path: `${output}-failed.png`, fullPage: true }); } catch { /* ignore */ }
  } finally {
    receipt.finished_utc = new Date().toISOString();
    fs.writeFileSync(`${output}.json`, JSON.stringify(receipt, null, 2));
    console.log(JSON.stringify({ ...receipt, evidence: `${output}.json` }));
    await browser.close();
  }
  if (receipt.status !== 'PASS') process.exitCode = 1;
})().catch(() => { console.error('Browser check failed; credentials not printed.'); process.exitCode = 1; });
