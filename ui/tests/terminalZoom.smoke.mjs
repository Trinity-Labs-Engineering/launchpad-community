// Run after npm run build, with CHROMIUM_BIN set if needed.
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '../../../houston/ui/node_modules/playwright');
const dist = fileURLToPath(new URL('../dist/', import.meta.url));
const server = createServer(async (req, res) => {
  try {
    const filename = path.join(dist, req.url === '/' ? 'index.html' : req.url.split('?')[0]);
    res.setHeader('Content-Type', filename.endsWith('.js') ? 'text/javascript' : filename.endsWith('.css') ? 'text/css' : filename.endsWith('.html') ? 'text/html' : 'application/octet-stream');
    res.end(await readFile(filename));
  } catch { res.writeHead(404); res.end(); }
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
let browser;
try {
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_BIN || '/usr/bin/chromium', args: ['--no-sandbox'] });
  for (const [width, height] of [[1560, 720]]) {
    const page = await browser.newPage({ viewport: { width, height }, hasTouch: true });
    await page.addInitScript(() => {
      window.testFootswitchSources = [];
      window.EventSource = class extends EventTarget {
        constructor() { super(); window.testFootswitchSources.push(this); }
        close() { window.testFootswitchSources = window.testFootswitchSources.filter(source => source !== this); }
      };
    });
    page.setDefaultTimeout(5000);
    const sizes = [];
    const inputs = [];
    let initialOutputSent = false;
    let debugRequests = 0;
    await page.route('**/api/**', async route => {
      const endpoint = new URL(route.request().url()).pathname;
      let body = { ok: true };
      if (endpoint === '/api/catalog') body = { version: 'test', instanceId: 'test', apps: [{ appId: 'terminal', title: 'Terminal', description: 'Shell', iconLetter: '>_', iconPrimary: '#111', iconAccent: '#fff', standard: true, installed: true }], installerApps: [], websites: [] };
      if (endpoint === '/api/terminal/start') body = { ok: true, sessionId: 'test' };
      if (endpoint === '/api/terminal/resize') sizes.push(route.request().postDataJSON());
      if (endpoint === '/api/terminal/input') inputs.push(route.request().postDataJSON().data);
      if (endpoint === '/api/terminal/debug-mode') debugRequests++;
      if (endpoint === '/api/terminal/poll') {
        await new Promise(resolve => setTimeout(resolve, 100));
        body = { ok: true, data: initialOutputSent ? '' : Buffer.from('Terminal ready').toString('base64'), next: 1, exited: false };
        initialOutputSent = true;
      }
      if (endpoint === '/api/updates/status') body = { ok: true, update: { state: 'idle' } };
      await route.fulfill({ json: body }).catch(() => {});
    });
    await page.goto(`http://127.0.0.1:${server.address().port}`);
    await page.getByRole('button', { name: 'Run Terminal' }).click();
    const toggle = page.getByRole('button', { name: 'Show Terminal Controls' });
    await page.locator('.terminal-screen').waitFor();
    assert.equal(await toggle.isVisible(), false, 'terminal chrome starts hidden for footswitch use');
    await page.waitForFunction(() => !document.querySelector('.osk-root--visible'));
    await page.locator('.terminal-app').tap({ position: { x: 2, y: 2 } });
    await toggle.waitFor();
    assert.equal(await page.locator('.terminal-toolbar').count(), 0,
      'controls and the on-screen keyboard are closed by default');
    const firstLineBefore = await page.locator('.terminal-screen').evaluate(element => element.getBoundingClientRect().top);
    await page.waitForTimeout(300);
    const defaultSize = sizes.at(-1);
    assert.deepEqual(defaultSize && { rows: defaultSize.rows, cols: defaultSize.cols >= 72 }, { rows: 20, cols: true },
      `the 1560x720 terminal starts with the 20 rows and 72 columns required by Appman: ${JSON.stringify(defaultSize)}`);
    const cursor = page.locator('.terminal-screen .xterm-cursor');
    await cursor.waitFor();
    await page.waitForTimeout(3100);
    assert.equal(await toggle.isVisible(), false, 'toggle hides after three seconds without a touch');
    assert.equal(await cursor.evaluate(element => getComputedStyle(element).outlineStyle), 'none',
      'the inactive cursor box disappears');
    assert.equal(await cursor.evaluate(element => getComputedStyle(element).backgroundColor), 'rgba(0, 0, 0, 0)',
      'the focused block cursor is transparent while idle');
    const footswitchInput = page.waitForResponse(response => new URL(response.url()).pathname === '/api/terminal/input');
    await page.evaluate(() => {
      for (const source of window.testFootswitchSources) {
        source.dispatchEvent(new MessageEvent('footswitch', { data: JSON.stringify({ switchId: 1, pressed: true }) }));
      }
    });
    await footswitchInput;
    assert.ok(inputs.includes('\x1b[25~'), 'physical footswitches still send input while idle');
    assert.equal(await toggle.isVisible(), false, 'footswitch input does not reveal terminal chrome');
    const physicalInput = page.waitForResponse(response => new URL(response.url()).pathname === '/api/terminal/input');
    await page.keyboard.type('x');
    await physicalInput;
    assert.ok(inputs.includes('x'), 'hardware typing still works after idle dismisses the keyboard');
    assert.equal(await toggle.isVisible(), false, 'hardware typing does not reveal terminal chrome');
    await page.locator('.terminal-app').tap({ position: { x: 2, y: 2 } });
    await toggle.waitFor();
    await toggle.click();
    const slider = page.getByRole('slider', { name: 'Terminal lines' });
    await slider.waitFor();
    assert.equal(await page.getByRole('textbox', { name: 'Terminal input' }).evaluate(element => element === document.activeElement), true,
      'unfolding the controls keeps hardware typing ready');
    const toolbar = page.locator('.terminal-toolbar');
    const touchTargets = await toolbar.getByRole('button').evaluateAll(buttons => buttons.map(button => {
      const { x, right, width, height } = button.getBoundingClientRect();
      return [button.textContent, x >= 0 && right <= innerWidth && width >= 56 && height >= 56];
    }));
    assert.ok(touchTargets.every(([, fits]) => fits), JSON.stringify(touchTargets));
    for (const [label, data] of [['Ctrl+C', '\x03'], ['Enter', '\r']]) {
      const input = page.waitForResponse(response => new URL(response.url()).pathname === '/api/terminal/input');
      await toolbar.getByRole('button', { name: label, exact: true }).tap();
      await input;
      assert.equal(inputs.at(-1), data, `${label} sends the matching terminal key`);
    }
    await page.getByRole('button', { name: 'Hide terminal controls' }).click();
    assert.equal(await page.locator('.terminal-screen').evaluate(element => element.getBoundingClientRect().top), firstLineBefore,
      'hiding controls restores the first terminal line position');
    await toggle.click();
    await toolbar.getByRole('button', { name: 'Debug Mode', exact: true }).tap();
    const debugDialog = page.getByRole('alertdialog', { name: 'Open Native Debug Mode?' });
    await debugDialog.waitFor();
    assert.match(await debugDialog.textContent(), /independent recovery terminal/i,
      'debug mode explains that it leaves the React kiosk');
    await debugDialog.getByRole('button', { name: 'Cancel' }).click();
    await debugDialog.waitFor({ state: 'detached' });
    await page.getByRole('button', { name: 'More' }).click();
    const extraKeys = page.getByRole('group', { name: 'Extra terminal keys' });
    await extraKeys.getByRole('button', { name: 'F12' }).waitFor();
    assert.equal(await extraKeys.getByRole('button', { name: 'Debug Mode' }).count(), 0);
    await page.getByRole('button', { name: 'More' }).click();
    await slider.fill('32');
    await page.waitForFunction(() => Number(document.querySelector('.terminal-zoom span').textContent.match(/\d+/)[0]) >= 32);
    await page.waitForTimeout(300);
    const last = sizes.at(-1);
    assert.ok(last && last.rows >= 24 && last.cols >= 80, `${width}x${height}: ${JSON.stringify(last)}`);
    const beforeKeyboard = sizes.at(-1);
    await page.getByRole('button', { name: 'Keyboard', exact: true }).click();
    await page.waitForFunction(() => document.querySelector('.osk-root--visible'));
    await page.waitForTimeout(400);
    const withKeyboard = sizes.at(-1);
    assert.ok(withKeyboard.rows === beforeKeyboard.rows && withKeyboard.cols === beforeKeyboard.cols,
      `keyboard overlays the terminal at its existing size: ${JSON.stringify({ beforeKeyboard, withKeyboard })}`);
    const keyboardInput = page.waitForResponse(response => new URL(response.url()).pathname === '/api/terminal/input');
    await page.getByRole('button', { name: 'q', exact: true }).tap();
    await keyboardInput;
    assert.ok(inputs.includes('q'), 'touch keyboard input still reaches the terminal');
    await toolbar.getByRole('button', { name: 'Keyboard', exact: true }).tap();
    await page.waitForTimeout(400);
    assert.deepEqual(sizes.at(-1), beforeKeyboard, 'hiding the keyboard restores the terminal rows');
    await slider.fill('12');
    await page.waitForTimeout(300);
    assert.ok(sizes.at(-1).rows < last.rows, 'zooming in reduces displayed lines');
    await page.getByRole('button', { name: 'Keyboard', exact: true }).click();
    await page.waitForFunction(() => document.querySelector('.osk-root--visible'));
    await page.waitForTimeout(3100);
    assert.equal(await page.locator('.terminal-toolbar').count(), 0, 'idle closes the expanded controls');
    await page.waitForFunction(() => !document.querySelector('.osk-root--visible'));
    await page.locator('.terminal-app').tap({ position: { x: 2, y: 2 } });
    await toggle.click();
    await toolbar.getByRole('button', { name: 'Debug Mode', exact: true }).tap();
    const handoff = page.waitForResponse(response => new URL(response.url()).pathname === '/api/terminal/debug-mode');
    await page.getByRole('button', { name: 'Open Debug Mode' }).click();
    await handoff;
    assert.equal(debugRequests, 1, 'confirming debug mode requests the native recovery handoff');
    await page.close();
  }
} finally { await browser?.close(); await new Promise(resolve => server.close(resolve)); }
