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
    response.setHeader('Content-Type', filename.endsWith('.js') ? 'text/javascript' : filename.endsWith('.css') ? 'text/css' : filename.endsWith('.html') ? 'text/html' : filename.endsWith('.otf') ? 'font/otf' : 'application/octet-stream');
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
    const creations = [];
    const operations = [];
    await page.route('**/api/**', async route => {
      const pathname = new URL(route.request().url()).pathname;
      const usb = { available: false, installed: false, localMounted: true, mode: 'local' };
      let result = { ok: true };
      if (pathname === '/api/catalog') result = { version: 'test', instanceId: 'test', apps: [], installerApps: [], websites: [] };
      if (pathname === '/api/files/storage') result = { ok: true, usb, trashSize: 0, userVolume: { total: 100, used: 30, available: 70, categories: [] }, dataPartition: { total: 100, used: 30, available: 70, categories: [] } };
      if (pathname === '/api/usb-transfer') result = { ok: true, usb };
      if (pathname === '/api/updates/status') result = { ok: true, update: { state: 'idle' } };
      if (pathname === '/api/storage/archives') result = { ok: true, usb, archives: [{ name: 'my_STAGE_archive.zip', size: 1234, modifiedAt: '2026-08-01T00:00:00Z' }] };
      if (pathname === '/api/storage/archive') creations.push(route.request().postDataJSON());
      if (pathname === '/api/storage/restore') {
        operations.push(route.request().postDataJSON());
        result = { ok: true, archive: { requiresFlatten: true, legacyCount: 18, skippedPresets: [{ name: "Broken amp", reason: "Missing archived NAM model" }] }, message: 'Archive imported.' };
      }
      await route.fulfill({ contentType: 'application/json', body: JSON.stringify(result) });
    });
    await page.goto(`http://127.0.0.1:${server.address().port}`);
    await page.getByRole('navigation', { name: 'Launchpad sections' }).getByRole('button', { name: 'Files', exact: true }).click();
    await page.getByRole('navigation', { name: 'Files pages' }).getByRole('button', { name: 'Storage', exact: true }).click();
    await page.getByRole('button', { name: 'Archives', exact: true }).click();
    const archiveActions = page.getByRole('navigation', { name: 'Archive Library actions' });
    const openCreate = archiveActions.getByRole('button', { name: 'Create', exact: true });
    await openCreate.tap();
    const create = page.getByRole('dialog', { name: 'Create Archive' });
    const name = create.getByRole('textbox', { name: 'Backup name' });
    await name.waitFor();
    const keyboard = page.locator('.osk-root--visible');
    await keyboard.waitFor();
    await page.waitForFunction(() => parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--osk-visible-height')) > 0);
    await page.evaluate(() => document.fonts.ready);
    const layout = await create.evaluate(dialog => {
      const bounds = dialog.getBoundingClientRect();
      const field = dialog.querySelector('input').getBoundingClientRect();
      const keyboardTop = document.querySelector('.osk-root--visible').getBoundingClientRect().top;
      const reservedHeight = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--osk-safe-area'));
      return {
        scrollHeight: dialog.scrollHeight, clientHeight: dialog.clientHeight,
        top: bounds.top, bottom: bounds.bottom, keyboardTop, reservedHeight,
        fieldWidth: field.width, dialogWidth: dialog.clientWidth,
        fieldRadius: getComputedStyle(dialog.querySelector('input')).borderRadius,
      };
    });
    assert.ok(layout.scrollHeight === layout.clientHeight && layout.top >= 0 && layout.bottom <= layout.keyboardTop && layout.reservedHeight === 0
      && Math.abs(layout.fieldWidth - layout.dialogWidth) < 1 && layout.fieldRadius === '0px',
    `${width}x${height}: create dialog or name field clipped with keyboard open: ${JSON.stringify(layout)}`);
    assert.deepEqual(await create.getByRole('button').allTextContents(), ['Cancel', 'Create']);
    const [cancelSize, createSize] = await create.getByRole('button').evaluateAll(buttons =>
      buttons.map(button => ({ width: button.offsetWidth, height: button.offsetHeight })));
    assert.ok(Math.abs(cancelSize.width - createSize.width) <= 1, 'Cancel and Create should have equal widths');
    const expectedHeight = Math.round(Math.min(132, Math.max(88, height * 0.17)));
    assert.equal(cancelSize.height, expectedHeight);
    assert.equal(createSize.height, expectedHeight);
    assert.equal(await create.locator('button svg').count(), 0);
    await name.fill('Test backup');
    await create.getByRole('button', { name: 'Create', exact: true }).tap();
    await create.waitFor({ state: 'hidden' });
    await keyboard.waitFor({ state: 'hidden' });
    assert.deepEqual(creations, [{ name: 'Test backup' }]);
    const archiveName = page.getByText('my_STAGE_archive', { exact: true });
    await page.waitForFunction(() => Array.from(document.querySelectorAll('*')).some(element =>
      element.textContent === 'my_STAGE_archive' && getComputedStyle(element).textTransform === 'none'));
    assert.equal(await archiveName.innerText(), 'my_STAGE_archive');
    await archiveName.tap();
    await archiveActions.getByRole('button', { name: 'Restore', exact: true }).tap();
    await page.getByRole('dialog', { name: 'Replace Artemis Data?' }).getByRole('button', { name: 'Merge', exact: true }).tap();
    const merge = page.getByRole('dialog', { name: 'Merge Archive' });
    await merge.getByRole('button', { name: 'Check', exact: true }).click();
    const flatten = merge.getByRole('button', { name: 'Flatten', exact: true });
    await flatten.waitFor();
    assert.match(await merge.innerText(), /18 legacy routes must be flattened/);
    assert.ok(await merge.evaluate(dialog => dialog.scrollHeight === dialog.clientHeight));
    await merge.locator('summary').click();
    await merge.getByText('Broken amp: Missing archived NAM model', { exact: true }).waitFor();
    const box = await flatten.boundingBox();
    assert.ok(box && box.y >= 0 && box.y + box.height <= height, `${width}x${height}: flatten action clipped`);
    assert.equal(operations.length, 1);
    assert.equal(operations[0].mode, 'inspect');
    await flatten.click();
    await page.waitForTimeout(100);
    assert.deepEqual(operations[1], { archive: 'my_STAGE_archive.zip', mode: 'merge', flatten: true });
    await context.close();
  }
  console.log('Archive merge compatibility flow passed at all viewport sizes.');
} finally {
  await browser?.close();
  await new Promise(resolve => server.close(resolve));
}
