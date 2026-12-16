import assert from 'node:assert/strict';
import { cp, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '../../../houston/ui/node_modules/playwright');
const temporary = await mkdtemp(join(tmpdir(), 'launchpad-webkiosk-zoom-'));
const extension = join(temporary, 'extension');
let context;

try {
  await cp(fileURLToPath(new URL('../../webkiosk/dismiss_extension', import.meta.url)), extension, { recursive: true });
  const worker = join(extension, 'background.js');
  // Keep the browser's startup requests away from any running Launchpad service.
  await writeFile(worker, 'globalThis.fetch = async () => Response.json({ ok: false }, { status: 503 });\n'
    + await readFile(worker, 'utf8'));
  context = await chromium.launchPersistentContext(join(temporary, 'profile'), {
    executablePath: process.env.CHROMIUM_BIN || '/usr/bin/chromium',
    viewport: { width: 1560, height: 720 },
    headless: true,
    ignoreDefaultArgs: ['--disable-extensions'],
    args: [
      '--window-size=1560,720',
      '--force-device-scale-factor=1',
      `--load-extension=${extension}`,
      `--disable-extensions-except=${extension}`,
    ],
  });
  await context.route('https://keyboard.example/**', route => route.fulfill({
    contentType: 'text/html',
    body: '<!doctype html><style>html { font-size: 10px } main { max-width: 800px; margin: auto }</style><main><input aria-label="Page input"></main>',
  }));
  const page = context.pages()[0];
  await page.goto('https://keyboard.example/');
  const openSettings = () => page.getByRole('button', { name: 'Zoom settings' }).click();
  const pageZoom = expected => page.waitForFunction(value => Math.abs(devicePixelRatio - value) < 0.001, expected);
  async function checkKeyboardGeometry() {
    const keyboard = page.locator('.osk-root--visible');
    await keyboard.evaluate(node => Promise.all(node.getAnimations().map(animation => animation.finished)));
    const geometry = await keyboard.evaluate(node => {
      const row = node.querySelector('.osk-row:last-child');
      const first = row.firstElementChild.getBoundingClientRect();
      const last = row.lastElementChild.getBoundingClientRect();
      const letter = row.children[1].getBoundingClientRect();
      return {
        left: first.left,
        rightGap: innerWidth - last.right,
        bottomGap: innerHeight - last.bottom,
        keyWidth: letter.width * devicePixelRatio,
        keyHeight: letter.height * devicePixelRatio,
      };
    });
    for (const gap of [geometry.left, geometry.rightGap, geometry.bottomGap]) assert.ok(Math.abs(gap) < 1);
    assert.ok(Math.abs(geometry.keyWidth - 130) < 1 && Math.abs(geometry.keyHeight - 130) < 1,
      JSON.stringify(geometry));
  }

  await pageZoom(2);
  const initialWidth = await page.evaluate(() => document.documentElement.clientWidth);
  assert.ok(initialWidth <= 800, `Default zoom should fit the site's layout, got ${initialWidth}px`);
  await page.getByRole('textbox', { name: 'Page input' }).focus();
  await checkKeyboardGeometry();

  await openSettings();
  await page.getByRole('button', { name: 'Zoom out' }).click();
  await pageZoom(1.9);
  await page.waitForFunction(() => document.querySelector('#launchpad-kiosk-controls').shadowRoot
    .querySelector('.zoom-value').textContent === '190%');
  assert.ok(await page.evaluate(() => document.documentElement.clientWidth) > initialWidth);
  await page.getByRole('button', { name: 'Zoom settings' }).click();
  await page.getByRole('textbox', { name: 'Page input' }).focus();
  await checkKeyboardGeometry();

  await openSettings();
  await page.getByRole('button', { name: 'Zoom in' }).click();
  await pageZoom(2);
  console.log('Webkiosk zoom changes the website viewport and preserves keyboard key height.');
} finally {
  await context?.close();
  await rm(temporary, { recursive: true, force: true });
}
