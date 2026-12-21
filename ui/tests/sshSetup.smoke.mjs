// Build first: npm run build. Exercises the real UI and on-screen keyboard.
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '../../../houston/ui/node_modules/playwright');
const dist = fileURLToPath(new URL('../dist/', import.meta.url));
const server = createServer(async (request, response) => {
  try {
    const filename = path.join(dist, request.url === '/' ? 'index.html' : request.url.split('?')[0]);
    const body = await readFile(filename);
    response.setHeader('Content-Type', filename.endsWith('.js') ? 'text/javascript' : filename.endsWith('.css') ? 'text/css' : filename.endsWith('.html') ? 'text/html' : 'application/octet-stream');
    response.end(body);
  } catch { response.writeHead(404); response.end(); }
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
let browser;
try {
  browser = await chromium.launch({ headless: true, ...(process.env.CHROMIUM_BIN ? { executablePath: process.env.CHROMIUM_BIN } : {}), args: ['--no-sandbox'] });
  for (const [width, height] of [[1560, 720]]) {
    const context = await browser.newContext({ viewport: { width, height }, hasTouch: true });
    const page = await context.newPage();
    let attempts = 0;
    let enabled = false;
    await page.route('**/api/**', async route => {
      const pathname = new URL(route.request().url()).pathname;
      let result = { ok: true };
      let status = 200;
      const ssh = () => ({ available: true, enabled, mode: 'secure', hostname: 'artemis.local', username: 'dev', minimumPasswordLength: 6 });
      if (pathname === '/api/catalog') result = { version: 'test', instanceId: 'test', ipAddress: '192.168.1.42', apps: [], installerApps: [], websites: [] };
      if (pathname === '/api/system/ssh') result = { ok: true, ssh: ssh() };
      if (pathname === '/api/system/temperature') result = { ok: true, temperatureC: 55.5 };
      if (pathname === '/api/system/ssh/enable') {
        attempts++;
        assert.equal(route.request().postDataJSON().password, attempts <= 2 ? 'sixkey' : 'new password');
        if (attempts === 1) { status = 400; result = { ok: false, message: 'Unable to start SSH. Please try again.' }; }
        else { enabled = true; result = { ok: true, ssh: ssh() }; }
      }
      if (pathname === '/api/system/ssh/disable') { enabled = false; result = { ok: true, ssh: ssh() }; }
      if (pathname === '/api/usb-transfer') result = { ok: true, usb: { available: false, installed: false, localMounted: true, mode: 'local' } };
      if (pathname === '/api/updates/status') result = { ok: true, update: { state: 'idle' } };
      if (pathname === '/api/footswitch/status') result = { ok: true, footswitch: { enabled: false } };
      await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(result) });
    });
    await page.goto(`http://127.0.0.1:${server.address().port}`);
    await page.getByRole('navigation', { name: 'Launchpad sections' }).getByRole('button', { name: 'System', exact: true }).tap();
    await page.getByRole('navigation', { name: 'System pages' }).getByRole('button', { name: 'System', exact: true }).tap();
    await page.getByRole('button', { name: 'Network & SSH' }).tap();
    const network = page.getByRole('dialog', { name: 'Network & SSH' });
    const refreshIp = network.getByRole('button', { name: 'Refresh IP' });
    const open = network.getByRole('button', { name: 'Enable SSH', exact: true });
    assert.equal(await refreshIp.count(), 1);
    await network.getByText('192.168.1.42', { exact: true }).waitFor();
    const sshDisabled = network.getByText('Disabled', { exact: true });
    assert.equal(await sshDisabled.evaluate(element => getComputedStyle(element).color), 'rgb(255, 127, 127)');
    await open.tap();
    const dialog = page.getByRole('dialog', { name: 'Enable SSH' });
    await dialog.getByText('Choose a password of at least 6 characters for dev.', { exact: false }).waitFor();
    const password = dialog.getByLabel('Password', { exact: true });
    const confirmation = dialog.getByLabel('Confirm Password', { exact: true });
    const enable = dialog.getByRole('button', { name: 'Enable SSH', exact: true });
    const cancel = dialog.getByRole('button', { name: 'Cancel' });
    async function reachable(locator) {
      const bounds = await locator.boundingBox();
      const keyboard = await page.locator('.osk-root--visible').count() ? await page.locator('.osk-root--visible').boundingBox() : null;
      assert.ok(bounds && bounds.x >= 0 && bounds.y >= 0 && bounds.x + bounds.width <= width + 1 && bounds.y + bounds.height <= (keyboard?.y ?? height) + 1,
        `${width}x${height}: control outside keyboard-safe viewport: ${JSON.stringify({ bounds, keyboard })}`);
      assert.ok(await locator.evaluate(element => {
        const rect = element.getBoundingClientRect();
        return element.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2));
      }), 'Control is clipped or obscured');
    }
    const initialDialog = await dialog.boundingBox();
    await password.tap();
    await page.waitForFunction(() => parseFloat(document.documentElement.style.getPropertyValue('--osk-visible-height')) > 0);
    assert.equal(await page.locator('html').evaluate(html => getComputedStyle(html).getPropertyValue('--osk-safe-area').trim()), '0px');
    assert.ok(Math.abs(initialDialog.y + initialDialog.height / 2 - height / 2) < 2);
    assert.ok((await dialog.boundingBox()).y < initialDialog.y);
    for (const control of [password, confirmation, enable, cancel]) await reachable(control);
    const key = await page.locator('.osk-key').filter({ hasText: /^a$/i }).boundingBox();
    assert.ok(Math.abs(key.width - key.height) < 0.1);
    const hideKeyboard = async () => {
      await page.locator('.osk-root--visible').getByRole('button', { name: 'HIDE', exact: true }).tap();
    };
    assert.match(await page.locator('.osk-panel').evaluate(element => getComputedStyle(element).backgroundColor), /^rgb\(/);
    assert.equal(await page.locator('.osk-root').evaluate(element => getComputedStyle(element).transitionProperty.includes('opacity')), false);
    await page.locator('.osk-key').filter({ hasText: /^a$/i }).tap();
    assert.match(await password.inputValue(), /^[aA]$/);
    await dialog.getByRole('button', { name: 'Show passwords', exact: true }).tap();
    assert.equal(await password.getAttribute('type'), 'text');
    assert.equal(await confirmation.getAttribute('type'), 'text');
    await dialog.getByRole('button', { name: 'Hide passwords', exact: true }).tap();
    assert.equal(await password.getAttribute('type'), 'password');
    assert.equal(await confirmation.getAttribute('type'), 'password');
    assert.ok(await dialog.locator('.ssh-dialog-body').evaluate(element => element.scrollWidth <= element.clientWidth));
    await hideKeyboard();
    await cancel.tap();
    await dialog.waitFor({ state: 'detached' });
    await page.waitForFunction(() => document.activeElement?.textContent?.trim() === 'Enable SSH');
    await page.waitForFunction(() => document.documentElement.style.getPropertyValue('--osk-safe-area') === '0px');
    await open.tap();
    assert.equal(await password.inputValue(), '');
    assert.equal(await confirmation.inputValue(), '');
    await password.tap();
    await password.fill('sixkey');
    await confirmation.tap();
    await confirmation.fill('mismatch');
    await hideKeyboard();
    for (const control of [password, confirmation, enable, cancel]) await reachable(control);
    if (process.env.SSH_SETUP_SCREENSHOT_DIR) await page.screenshot({ path: path.join(process.env.SSH_SETUP_SCREENSHOT_DIR, `ssh-setup-${width}x${height}.png`) });
    await enable.tap();
    await dialog.getByRole('alert').filter({ hasText: 'Passwords do not match.' }).waitFor();
    assert.equal(attempts, 0);
    await reachable(enable);
    await confirmation.fill('sixkey');
    await hideKeyboard();
    await enable.tap();
    await dialog.getByRole('alert').filter({ hasText: 'Unable to start SSH.' }).waitFor();
    await reachable(enable);
    await reachable(cancel);
    await enable.tap();
    await dialog.waitFor({ state: 'detached' });
    assert.equal(attempts, 2);
    await page.getByRole('button', { name: 'Disable SSH', exact: true }).waitFor();
    assert.equal(await network.getByText('Enabled', { exact: true }).evaluate(element => getComputedStyle(element).color), 'rgb(134, 239, 172)');
    await page.waitForFunction(() => document.documentElement.style.getPropertyValue('--osk-safe-area') === '0px');
    const changeButton = network.getByRole('button', { name: 'Change SSH Password', exact: true });
    assert.equal(await changeButton.locator('span').evaluate(element => element.scrollWidth <= element.clientWidth), true, `${width}x${height}: SSH button text clipped`);
    const changeDialog = page.getByRole('dialog', { name: 'Change SSH Password' });
    await changeButton.focus();
    await page.keyboard.press('Enter');
    await changeDialog.waitFor();
    await page.keyboard.press('Escape');
    await changeDialog.waitFor({ state: 'detached' });
    await page.waitForFunction(() => document.activeElement?.textContent?.trim() === 'Change SSH Password');
    await changeButton.tap();
    await changeDialog.getByLabel('Password', { exact: true }).fill('new password');
    await changeDialog.getByLabel('Confirm Password', { exact: true }).fill('new password');
    await hideKeyboard();
    await changeDialog.getByRole('button', { name: 'Change Password', exact: true }).tap();
    await changeDialog.waitFor({ state: 'detached' });
    assert.equal(attempts, 3);
    await page.getByRole('button', { name: 'Disable SSH', exact: true }).tap();
    await page.getByRole('button', { name: 'Enable SSH', exact: true }).waitFor();
    await context.close();
    console.log(`PASS: ${width}x${height}, Network & SSH dialog, keyboard, validation, retry, and SSH setup`);
  }
} finally {
  await browser?.close();
  await new Promise(resolve => server.close(resolve));
}
