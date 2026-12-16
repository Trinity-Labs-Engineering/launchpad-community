// Build first with npm run build. All device operations are mocked.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '../../../houston/ui/node_modules/playwright');
const server = createServer(async (request, response) => {
  const pathname = new URL(request.url, 'http://localhost').pathname;
  try {
    const file = await readFile(new URL('../dist' + (pathname === '/' ? '/index.html' : pathname), import.meta.url));
    response.setHeader('Content-Type', pathname.endsWith('.js') ? 'text/javascript' :
      pathname.endsWith('.css') ? 'text/css' : pathname === '/' ? 'text/html' : 'application/octet-stream');
    response.end(file);
  } catch {
    response.writeHead(404).end();
  }
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));

let browser;
try {
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_BIN, args: ['--no-sandbox'] });
  for (const [width, height] of [[1560, 720], [1024, 600], [780, 360], [320, 480], [320, 360]]) {
    const page = await browser.newPage({ viewport: { width, height }, hasTouch: true });
    const release = { version: 'v1.2.3', size: 1024 ** 3 };
    const saved = { size: 1024 ** 3, name: 'artemis-saved.raucb', path: 'artemis-saved.raucb' };
    const copied = { size: 1024 ** 3, name: 'artemis-new.raucb', path: 'artemis-new.raucb' };
    const older = { size: 1024 ** 3, name: 'old.RAUCB', path: 'previous/' + 'long-update-name-'.repeat(9) + 'old.RAUCB' };
    let bundles = [older];
    const idle = { state: 'idle', active: false };
    let online = { state: 'available', indicator: 'available', release, total: release.size };
    let usbEnabled = false;
    const writes = [];
    await page.route('**/api/**', async route => {
      const request = route.request();
      const { pathname } = new URL(request.url());
      if (request.method() === 'POST' && /^\/api\/(updates|usb-transfer|files)\//.test(pathname)) {
        writes.push([pathname, request.postDataJSON()]);
      }
      if (pathname === '/api/files/delete') {
        bundles = bundles.filter(bundle => !request.postDataJSON().paths.includes(bundle.path));
      }
      if (pathname === '/api/usb-transfer/enable') usbEnabled = true;
      if (pathname === '/api/usb-transfer/disable') usbEnabled = false;
      if (pathname === '/api/updates/online/check') online = { state: 'available', release, total: release.size };
      if (pathname === '/api/updates/online/download') online = { state: 'downloading', active: true, release, progress: 30 };
      if (pathname === '/api/updates/online/cancel') online = { state: 'cancelled', release };
      const usb = { mode: usbEnabled ? 'usb' : 'local', installed: true, available: !usbEnabled, localMounted: !usbEnabled };
      const data = pathname.startsWith('/api/updates/online') ? { online }
        : pathname.startsWith('/api/usb-transfer') ? { usb }
        : {
          '/api/catalog': { version: 'test', instanceId: 'test', apps: [
            { appId: 'houston', title: 'Houston', installed: true },
            { appId: 'other', title: 'Other app', installed: true },
          ], websites: [] },
          '/api/updates/status': { update: idle },
          '/api/updates/install': { update: idle },
          '/api/updates/bundles': { bundles },
        }[pathname];
      await route.fulfill({ json: { ok: true, ...data } });
    });

    const assertFits = async wizard => {
      await wizard.waitFor();
      const sizes = await wizard.evaluate(main => {
        const reminder = main.querySelector('.media-footnote');
        const instruction = main.querySelector('.wizard-instruction');
        const contentBox = instruction.parentElement.getBoundingClientRect();
        const instructionBox = instruction.getBoundingClientRect();
        const contentEnd = instruction.parentElement.lastElementChild.getBoundingClientRect().bottom;
        const actions = main.querySelector('.transfer-actions');
        const steps = main.querySelector('.transfer-steps');
        const details = main.querySelector('.update-bundle-details');
        const detailsBox = details?.getBoundingClientRect();
        const detailText = details?.querySelectorAll('span, small');
        return {
          prose: [reminder.textContent, main.querySelectorAll('h2').length],
          widthFits: main.scrollWidth <= main.clientWidth + 1,
          heightFits: main.scrollHeight <= main.clientHeight + 1,
          order: contentEnd <= actions.getBoundingClientRect().top
            && actions.getBoundingClientRect().bottom <= steps.getBoundingClientRect().top,
          bundleTextMatchesWarning: !detailText || [...detailText].every(item =>
            getComputedStyle(item).fontSize === getComputedStyle(reminder).fontSize),
          centered: detailsBox
            ? Math.abs((detailsBox.top - instructionBox.bottom) - (actions.getBoundingClientRect().top - detailsBox.bottom)) <= 1
            : Math.abs((instructionBox.top + contentEnd) - (contentBox.top + contentBox.bottom)) <= 1,
          instructionSize: parseFloat(getComputedStyle(instruction).fontSize),
          equalActions: !main.classList.contains('updates-page') || [...actions.children].every(button => {
            const rect = button.getBoundingClientRect();
            return Math.abs(rect.width - actions.firstElementChild.getBoundingClientRect().width) <= 1
              && Math.abs(rect.height - actions.getBoundingClientRect().height) <= 1;
          }),
          actionHeight: actions.offsetHeight,
          actionWidth: actions.offsetWidth,
          mainWidth: main.clientWidth,
        };
      });
      assert.deepEqual(sizes.prose, ['Keep Artemis powered on.', 1]);
      assert.ok(sizes.widthFits && sizes.heightFits && sizes.order && sizes.equalActions && sizes.centered && sizes.bundleTextMatchesWarning && sizes.actionHeight >= 48
        && sizes.instructionSize >= 18 && sizes.actionWidth >= sizes.mainWidth * 0.9, `${width}×${height}: ${JSON.stringify(sizes)}`);
    };
    const previewSteps = async wizard => {
      const steps = wizard.locator('.transfer-steps button');
      const current = await steps.evaluateAll(items => items.findIndex(item => item.hasAttribute('aria-current')));
      for (let index = 0; index < await steps.count(); index++) {
        await steps.nth(index).tap();
        await assertFits(wizard);
      }
      await steps.nth(current).tap();
    };

    await page.goto(`http://127.0.0.1:${server.address().port}`);
    if (width === 1560) {
      const shortcut = page.getByRole('button', { name: 'Open Wi-Fi Updates' });
      const size = await shortcut.boundingBox();
      for (const indicator of ['checking', 'ahead', 'current', 'available']) {
        online.indicator = indicator;
        await page.locator(`.update-shortcut[data-update="${indicator}"]`).waitFor();
        assert.equal(await shortcut.locator('.update-badge').count(), indicator === 'current' ? 0 : 1);
        assert.deepEqual(await shortcut.boundingBox(), size);
      }
    }
    const carousel = page.getByRole('navigation', { name: 'Carousel traversal' });
    const next = carousel.getByRole('button', { name: 'Next Item' });
    const previous = carousel.getByRole('button', { name: 'Previous Item' });
    const arrowFill = button => button.locator('svg').evaluate(icon => getComputedStyle(icon).fill);
    assert.equal(await arrowFill(next), 'rgb(255, 255, 255)');
    await next.tap();
    assert.equal(await arrowFill(previous), 'rgb(255, 255, 255)');
    await previous.tap();
    const groups = page.getByRole('navigation', { name: 'Launchpad sections' });
    const system = page.getByRole('navigation', { name: 'System pages' });
    const back = groups.getByRole('button', { name: 'Back' });
    const wifi = page.getByRole('main', { name: 'Wi-Fi updates' });
    const usb = page.getByRole('main', { name: 'USB updates' });
    await groups.getByRole('button', { name: 'System' }).tap();
    if (width === 1560) {
      await system.getByRole('button', { name: 'System', exact: true }).tap();
      const refresh = page.getByRole('button', { name: 'Refresh IP' });
      const notice = page.getByRole('button', { name: /Dismiss notification/ });
      await refresh.scrollIntoViewIfNeeded();
      const before = await refresh.boundingBox();
      await refresh.tap();
      await notice.waitFor();
      assert.deepEqual(await refresh.boundingBox(), before);
      assert.equal(await page.locator('.system-content').evaluate(el => getComputedStyle(el).scrollbarWidth), 'none');
      await notice.tap();
      await notice.waitFor({ state: 'hidden' });
      await refresh.tap();
      await notice.waitFor();
      await notice.waitFor({ state: 'hidden', timeout: 6000 });
      await back.tap();
    }
    const usbButton = system.getByRole('button', { name: 'Open USB Updates' });
    assert.ok(await usbButton.evaluate(button => {
      const tile = button.parentElement.getBoundingClientRect();
      const rect = button.getBoundingClientRect();
      const style = getComputedStyle(button);
      const label = button.querySelector('span');
      const icon = button.querySelector('svg');
      const iconBox = icon.getBoundingClientRect();
      const description = button.parentElement.querySelector('.category-choice-description').getBoundingClientRect();
      return rect.width > rect.height && tile.right - rect.right < 10 && tile.bottom - rect.bottom < 10
        && style.backgroundColor === 'rgb(59, 130, 246)' && style.color === 'rgb(18, 18, 18)'
        && label.textContent === 'USB' && iconBox.right <= label.getBoundingClientRect().left
        && Math.abs(parseFloat(getComputedStyle(label).fontSize) - 1.5 * parseFloat(style.fontSize)) < 0.01
        && Math.abs(iconBox.width - rect.height * 0.6) <= 1
        && label.getBoundingClientRect().right <= rect.right
        && (description.right <= rect.left || description.bottom <= rect.top);
    }));
    await system.getByRole('button', { name: 'Updates', exact: true }).tap();
    await previewSteps(wifi);
    assert.equal(await wifi.getByRole('tab').count(), 0);
    assert.deepEqual(writes, []);
    assert.equal(await wifi.getByRole('button', { name: 'Check for Updates' }).count(), 0);
    await wifi.getByRole('button', { name: 'Review Space' }).tap();
    await wifi.getByText(older.path, { exact: true }).waitFor();
    await assertFits(wifi);
    await wifi.getByRole('button', { name: 'Download Update' }).tap();
    await wifi.getByRole('progressbar', { name: 'Bundle download' }).waitFor();
    await assertFits(wifi);
    await wifi.getByRole('button', { name: 'Cancel Download' }).tap();
    await wifi.getByRole('button', { name: 'Review Space' }).waitFor();
    online = { state: 'ready', release, path: 'wifi.raucb' };
    await wifi.getByRole('button', { name: 'Install Update' }).tap();
    await page.getByRole('button', { name: 'Install Now' }).tap();
    assert.deepEqual(writes.at(-1), ['/api/updates/install', { path: 'wifi.raucb' }]);

    await back.tap();
    await usbButton.tap();
    const enable = usb.getByRole('button', { name: 'Enable USB' });
    const remove = usb.getByRole('button', { name: 'Delete Bundle' });
    const confirm = page.getByRole('dialog', { name: 'Delete This Bundle?' });
    await remove.tap();
    await confirm.getByText(older.path, { exact: true }).waitFor();
    await confirm.getByRole('button', { name: 'Skip for Now' }).tap();
    assert.equal(writes.some(([path]) => path === '/api/files/delete'), false);
    await remove.tap();
    await confirm.getByRole('button', { name: 'Delete Bundle' }).tap();
    await usb.getByRole('heading', { name: 'No saved bundles to delete.' }).waitFor();
    await usb.getByRole('button', { name: 'Continue' }).tap();
    await enable.waitFor();
    await usb.getByRole('heading', { name: /Connect Artemis/ }).waitFor();
    await previewSteps(usb);
    assert.equal(await usb.getByRole('button', { name: 'Back', exact: true }).count(), 0);
    await back.tap();
    await back.tap();
    bundles = [saved, older];
    await usbButton.tap();
    await usb.getByText(saved.path, { exact: true }).waitFor();
    await assertFits(usb);
    await usb.getByRole('button', { name: 'Next: Saved Bundle' }).tap();
    await usb.getByText(older.path, { exact: true }).waitFor();
    await remove.tap();
    await confirm.getByRole('button', { name: 'Delete Bundle' }).tap();
    await usb.getByText(saved.path, { exact: true }).waitFor();
    assert.deepEqual(bundles, [saved]);
    await usb.getByRole('button', { name: 'Use Saved Bundle' }).tap();
    await usb.getByRole('heading', { name: /artemis-saved/ }).waitFor();
    await assertFits(usb);
    await usb.getByRole('button', { name: 'Copy a New Bundle' }).tap();
    await usb.getByRole('button', { name: 'Continue' }).tap();
    await enable.tap();
    await usb.getByRole('button', { name: 'I’ve Finished Copying' }).waitFor();
    await groups.getByRole('button', { name: 'System' }).tap();
    await usbButton.tap();
    await usb.getByRole('button', { name: 'I’ve Finished Copying' }).tap();
    await assertFits(usb);
    const finish = usb.getByRole('button', { name: 'Finish USB' });
    assert.ok(await finish.isDisabled());
    assert.equal(await usb.getByRole('button', { name: 'Back' }).count(), 0);
    await back.tap();
    await usb.getByRole('button', { name: 'I’ve Finished Copying' }).tap();
    await usb.getByText('Ejected', { exact: true }).tap();
    bundles = [copied, saved];
    await finish.tap();
    const installChoice = usb.getByRole('group', { name: 'Bundle to Install' });
    await installChoice.waitFor();
    await installChoice.getByText(copied.path, { exact: true }).waitFor();
    await installChoice.getByRole('button', { name: 'Next: Bundle to Install' }).tap();
    await installChoice.getByRole('button', { name: 'Next: Bundle to Install' }).tap();
    assert.deepEqual(writes.at(-1), ['/api/updates/bundles', { previousPath: saved.path }]);
    await assertFits(usb);
    await usb.getByRole('button', { name: 'Install Update' }).tap();
    await page.getByRole('button', { name: 'Install Now' }).tap();
    assert.deepEqual(writes.at(-1), ['/api/updates/install', { path: copied.path }]);

    await groups.getByRole('button', { name: 'Files' }).tap();
    await page.getByRole('button', { name: 'Import NAM' }).tap();
    const imports = page.getByRole('main', { name: 'NAM USB transfer' });
    await previewSteps(imports);
    await imports.getByRole('button', { name: 'Transfer from Computer' }).tap();
    await imports.getByRole('button', { name: 'Enable USB' }).tap();
    await imports.getByRole('button', { name: 'I’ve Finished Copying' }).tap();
    await assertFits(imports);
    await imports.getByText('Ejected', { exact: true }).tap();
    await imports.getByRole('button', { name: 'Finish USB Transfer' }).tap();
    await imports.getByRole('button', { name: 'Open Houston' }).waitFor();
    await assertFits(imports);
    await page.close();
    console.log(`Update and USB transfer wizards fit at ${width}×${height}.`);
  }
} finally {
  await browser?.close();
  server.close();
}
