// Build first with npm run build. Device calls are intercepted in the browser.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '../../../houston/ui/node_modules/playwright');
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_BIN, args: ['--no-sandbox'] });
const origin = 'http://127.0.0.1:8764';
const networks = Array.from({ length: 30 }, (_, i) => ({
  ssid: 'guest_NETWORK ' + (i + 1), signal: 80, security: '--', connected: i === 0,
}));

async function checkAutofill(page, fields) {
  const cdp = await page.context().newCDPSession(page);
  try {
    await cdp.send('DOM.enable');
    await cdp.send('CSS.enable');
    await cdp.send('DOM.getDocument', { depth: -1, pierce: true });
    for (const field of fields) {
      const box = await field.boundingBox();
      // Sample the painted background clear of the text and focus outline.
      const clip = { x: Math.floor(box.x + box.width - 12), y: Math.floor(box.y + 8), width: 4, height: 4 };
      const normal = await page.screenshot({ clip });
      const { nodeId } = await cdp.send('DOM.getNodeForLocation', { x: clip.x, y: clip.y });
      await cdp.send('CSS.forcePseudoState', { nodeId, forcedPseudoClasses: ['autofill'] });
      assert.ok(await field.evaluate(input => input.matches(':autofill')));
      assert.deepEqual(await page.screenshot({ clip }), normal, 'Autofill must preserve the charcoal background');
      assert.equal(await field.evaluate(input => getComputedStyle(input).webkitTextFillColor), 'rgb(255, 255, 255)');
      await cdp.send('CSS.forcePseudoState', { nodeId, forcedPseudoClasses: [] });
    }
  } finally {
    await cdp.detach();
  }
}

try {
  const width = 1560;
  const height = 720;
  for (const embedded of [false, true]) {
    const page = await browser.newPage({ viewport: { width, height }, hasTouch: true });
    let finishScan;
    let scan = new Promise(resolve => { finishScan = resolve; });
    let scanResults = [];
    await page.route('**/*', async route => {
      const { pathname } = new URL(route.request().url());
      if (pathname === '/houston') {
        return route.fulfill({ contentType: 'text/html', body: '<body style="margin:0"><iframe title="Wi-Fi" src="' + origin + '/?device=wifi" style="width:100%;height:calc(100dvh - 54px);border:0"></iframe></body>' });
      }
      if (pathname.startsWith('/api/')) {
        if (pathname === '/api/wifi') await scan;
        const status = { ok: true, connected: true, message: 'Connected' };
        const results = {
          '/api/catalog': { apps: [{ appId: 'houston', title: 'Houston', installed: true }], websites: [], installerApps: [] },
          '/api/packages': { packages: ['calculator', 'btop'].map(key => ({ key, title: key, installed: true, actions: ['launch'], notes: [] })) },
          '/api/wifi/status': status,
          '/api/wifi': { status, networks: scanResults },
          '/api/updates/status': { update: { state: 'idle' } },
        };
        return route.fulfill({ json: { ok: true, ...results[pathname] } });
      }
      const file = fileURLToPath(new URL('../dist' + (pathname === '/' ? '/index.html' : pathname), import.meta.url));
      return route.fulfill({ path: file });
    });
    await page.goto(embedded ? 'http://127.0.0.1:5173/houston' : origin);
    const view = embedded ? page.frameLocator('iframe') : page;
    if (!embedded) {
      const cards = page.locator('.carousel-cell h2');
      await cards.filter({ hasText: 'btop' }).waitFor({ state: 'attached' });
      assert.deepEqual(await cards.allTextContents(), ['Houston', 'btop']);
      await page.getByRole('button', { name: /Open Wi-Fi settings/ }).tap();
    }

    const ssid = view.getByLabel('SSID', { exact: true });
    const password = view.getByLabel('Password', { exact: true });
    const list = view.locator('.network-list');
    const actions = view.getByRole('navigation', { name: 'Wi-Fi actions' });
    for (const title of ['Scanning for Wi-Fi Networks…', 'No Networks Found']) {
      const heading = list.getByRole('heading', { name: title });
      await heading.waitFor();
      assert.ok(await heading.evaluate(el => {
        const region = el.closest('.network-list').getBoundingClientRect();
        const first = el.getBoundingClientRect();
        const last = el.parentElement.lastElementChild.getBoundingClientRect();
        return Math.abs(first.left + first.right - region.left - region.right) < 2
          && Math.abs(first.top + last.bottom - region.top - region.bottom) < 2
          && parseFloat(getComputedStyle(el).fontSize) >= 24;
      }), 'Centre the scan message in the network list');
      finishScan();
    }
    const indicator = actions.getByRole('status');
    const statusLabel = indicator.locator('span');
    await indicator.getByText('Connected', { exact: true }).waitFor();
    const font = el => {
      const style = getComputedStyle(el);
      return [style.fontFamily, style.fontSize, style.fontWeight, style.lineHeight, style.letterSpacing, style.textTransform];
    };
    assert.deepEqual(await statusLabel.evaluate(font), await actions.getByRole('button', { name: 'Connect', exact: true }).locator('span').evaluate(font));
    const fill = el => getComputedStyle(el).backgroundColor;
    const green = 'rgb(21, 128, 61)';
    assert.equal(await indicator.evaluate(fill), green);
    scan = new Promise(resolve => { finishScan = resolve; });
    scanResults = networks;
    await actions.getByRole('button', { name: 'Refresh' }).tap();
    await indicator.getByText('Scanning', { exact: true }).waitFor();
    assert.equal(await indicator.evaluate(fill), green);
    assert.equal(await indicator.evaluate(el => getComputedStyle(el).animationName), 'none');
    assert.notEqual(await indicator.locator('svg').evaluate(el => getComputedStyle(el).animationName), 'none');
    finishScan();
    await indicator.getByText('Connected', { exact: true }).waitFor();
    assert.equal(await indicator.locator('svg').evaluate(el => getComputedStyle(el).animationName), 'none');
    await list.locator('.network-row').first().waitFor();
    assert.equal(await list.locator('.network-button strong').first().innerText(), networks[0].ssid);
    for (const button of await actions.getByRole('button').all()) {
      assert.ok(await button.evaluate(el => {
        const icon = el.querySelector('svg').getBoundingClientRect();
        const label = el.querySelector('span');
        const text = label.getBoundingClientRect();
        return icon.right <= text.left && Math.abs(icon.top + icon.bottom - text.top - text.bottom) < 2
          && label.scrollWidth <= label.clientWidth + 1;
      }), 'Show the complete Wi-Fi action label beside its icon at ' + width + 'px');
    }
    for (const section of [view.locator('.wifi-form'), list, list.locator('.network-row').first(), view.getByRole('navigation', { name: 'Wi-Fi actions' })]) {
      const box = await section.boundingBox();
      assert.ok(box && Math.abs(box.x) < 1 && Math.abs(box.width - width) < 1, 'Wi-Fi section must span the viewport');
    }
    for (const field of [ssid, password]) {
      const styles = await field.evaluate(input => {
        const style = getComputedStyle(input);
        const box = input.getBoundingClientRect();
        const label = input.labels[0].getBoundingClientRect();
        return {
          height: box.height, radius: style.borderRadius, background: style.backgroundColor,
          text: style.color, placeholder: getComputedStyle(input, '::placeholder').color,
          centered: style.paddingTop === style.paddingBottom && Math.abs((label.top + label.bottom - box.top - box.bottom) / 2) < 1,
        };
      });
      assert.ok(styles.height >= 72 && styles.radius === '0px' && styles.centered);
      assert.equal(styles.background, 'rgb(18, 18, 18)');
      assert.equal(styles.text, 'rgb(255, 255, 255)');
      assert.equal(styles.placeholder, styles.text);
    }
    await checkAutofill(page, [ssid, password]);
    assert.equal(await list.evaluate(el => getComputedStyle(el).scrollbarWidth), 'none');
    const last = list.locator('.network-button').last();
    await last.scrollIntoViewIfNeeded();
    assert.ok(await list.evaluate(el => el.scrollTop > 0));
    await last.tap();
    assert.equal(await ssid.inputValue(), networks.at(-1).ssid);
    await password.tap();
    await view.locator('.osk-root--visible').waitFor();
    await password.fill('guest password');
    await view.getByRole('button', { name: 'Show password' }).tap();
    assert.equal(await password.getAttribute('type'), 'text');
    assert.equal(await password.inputValue(), 'guest password');
    await password.tap();
    await view.locator('.osk-root--visible').waitFor();
    const connection = page.waitForRequest(request => request.url() === origin + '/api/wifi/connect');
    await view.getByRole('button', { name: 'Connect', exact: true }).tap();
    assert.deepEqual((await connection).postDataJSON(), { ssid: networks.at(-1).ssid, password: 'guest password' });
    await page.close();
  }
  console.log('PASS Wi-Fi controls and scrolling in both views at ' + width + '×' + height);
} finally {
  await browser.close();
}
