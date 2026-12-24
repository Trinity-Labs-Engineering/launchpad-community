// Build first: npm run build. Check the System layout at the device resolution.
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
    response.setHeader('Content-Type', filename.endsWith('.js') ? 'text/javascript' : filename.endsWith('.css') ? 'text/css' : filename.endsWith('.svg') ? 'image/svg+xml' : filename.endsWith('.html') ? 'text/html' : 'application/octet-stream');
    response.end(body);
  } catch { response.writeHead(404); response.end(); }
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
let browser;
try {
  browser = await chromium.launch({ headless: true, ...(process.env.CHROMIUM_BIN ? { executablePath: process.env.CHROMIUM_BIN } : {}), args: ['--no-sandbox'] });
  const [width, height] = [1560, 720];
  const context = await browser.newContext({ viewport: { width, height }, hasTouch: true, reducedMotion: 'reduce' });
  const page = await context.newPage();
  let selectedFrames = 32;
  let namMode = 'lite';
  let rejectSave = false;
  let uartEnabled = true;
  let language = 'en';
  let firmware = { state: 'idle', available: true, active: false, required: false };
  let flashRequests = 0;
  const palette = ['#E63946', '#F15025', '#00C46E', '#0EA5E9', '#FF00FF'];
  const balance = { red: 46, green: 32, blue: 32 };
  const defaults = { palette, colors: {}, whiteBalance: balance };
  let savedProfile = { ...defaults };
  const writes = [];
  await page.route('**/api/**', async route => {
    const pathname = new URL(route.request().url()).pathname;
    let result = { ok: true };
    let status = 200;
    if (pathname === '/api/catalog') result = {
      version: '1.0', osVersion: '1.1.3', ipAddress: '192.168.1.42', buildHash: 'dc60-7022-74db-0b71', instanceId: 'test', apps: [], installerApps: [], websites: []
    };
    if (pathname === '/api/wifi/ip') result = { ok: true, ipAddress: '192.168.1.105' };
    if (pathname === '/api/system/ssh') result = { ok: true, ssh: {
      available: true, enabled: true, mode: 'development', disabledOnBoot: true, hostname: 'artemis.local', username: 'dev'
    } };
    if (pathname === '/api/system/temperature') result = { ok: true, temperatureC: 55.5 };
    if (pathname === '/api/footswitch/uart') uartEnabled = route.request().postDataJSON().enabled;
    if (pathname === '/api/footswitch/status' || pathname === '/api/footswitch/uart') {
      result = { ok: true, footswitch: { enabled: uartEnabled, listenerActive: uartEnabled, suspended: false } };
    }
    if (pathname === '/api/updates/firmware/flash') {
      flashRequests += 1;
      firmware = { ...firmware, state: 'flashing', active: true };
      setTimeout(() => {
        firmware = flashRequests === 1
          ? { ...firmware, state: 'failed', active: false, message: 'STM32 did not respond.' }
          : { ...firmware, state: 'succeeded', active: false, required: false };
      }, 900);
    }
    if (['/api/updates/status', '/api/updates/firmware/flash'].includes(pathname)) {
      result = { ok: true, update: { state: 'idle', firmware } };
    }
    if (pathname === '/api/usb-transfer') result = { ok: true, usb: { available: false } };
    if (pathname === '/api/system/nam-mode') {
      if (route.request().method() === 'POST') namMode = route.request().postDataJSON().mode;
      result = { ok: true, mode: namMode };
    }
    if (pathname === '/api/system/language') {
      if (route.request().method() === 'POST') language = route.request().postDataJSON().language;
      result = { language };
    }
    if (pathname === '/api/system/led-calibration') {
      if (route.request().method() === 'POST') {
        const profile = route.request().postDataJSON();
        if (profile.action === 'save') savedProfile = profile;
      } else result = { ...savedProfile, defaults, profiles: {}, activeProfile: '' };
    }
    if (pathname === '/api/system/audio-buffer') {
      if (route.request().method() === 'POST') {
        const { frames } = route.request().postDataJSON();
        writes.push(frames);
        await new Promise(resolve => setTimeout(resolve, 220));
        assert.ok([32, 64].includes(frames));
        if (!rejectSave) selectedFrames = frames;
      }
      result = { ok: true, available: true, activeFrames: selectedFrames, selectedFrames, restartRequired: false };
      if (rejectSave && route.request().method() === 'POST') { status = 500; result = { ok: false, message: 'Unable to save JACK buffer size.' }; }
    }
    await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(result) });
  });
  await page.goto(`http://127.0.0.1:${server.address().port}`);
  await page.getByRole('navigation', { name: 'Launchpad sections' }).getByRole('button', { name: 'System', exact: true }).tap();
  await page.getByRole('navigation', { name: 'System pages' }).getByRole('button', { name: 'System', exact: true }).tap();
  await page.getByRole('heading', { name: 'Launchpad', exact: true }).waitFor();
  await page.getByText('Version 1.0', { exact: true }).waitFor();
  await page.getByText('Version 1.1.3', { exact: true }).waitFor();
  const hash = page.getByText('dc60-7022-74db-0b71', { exact: true });
  assert.equal(await hash.count(), 0);
  const version = page.getByRole('button', { name: 'Version 1.1.3' });
  await version.tap();
  await hash.tap();
  await version.waitFor();
  const system = page.locator('.system-content');
  const audio = page.getByRole('dialog', { name: 'Audio' });
  const options = audio.getByRole('group', { name: 'JACK Buffer Size' });
  const hardware = page.getByRole('dialog', { name: 'Hardware' });
  const openSection = name => system.getByRole('button', { name, exact: true }).tap();
  const closeSection = dialog => dialog.getByRole('button', { name: 'Close', exact: true }).tap();
  await system.getByText('32 Frames, Lite', { exact: true }).waitFor();
  await system.getByText('55.5°C').waitFor();
  await system.getByRole('img', { name: 'Active' }).waitFor();
  if (process.env.AUDIO_BUFFER_SCREENSHOT_DIR) await page.screenshot({ path: path.join(process.env.AUDIO_BUFFER_SCREENSHOT_DIR, 'system.png') });
  await openSection('Hardware');
  await hardware.getByText('55.5°C').waitFor();
  const disableUart = hardware.getByRole('button', { name: 'Disable UART' });
  const reflashButton = hardware.getByRole('button', { name: 'Reflash Firmware' });
  const uart = await disableUart.boundingBox();
  const reflash = await reflashButton.boundingBox();
  assert.ok(uart && reflash && uart.y === reflash.y && uart.x + uart.width <= reflash.x);
  assert.equal(await reflashButton.evaluate(element => getComputedStyle(element).backgroundColor), 'rgb(18, 18, 18)');
  await reflashButton.tap();
  const manualFlash = page.getByRole('dialog', { name: 'Reflash Firmware?' });
  await manualFlash.getByRole('button', { name: 'Skip for Now' }).tap();
  firmware = { ...firmware, state: 'required', required: true };
  const requiredFlash = page.getByRole('dialog', { name: 'Firmware Update Required' });
  await requiredFlash.getByRole('button', { name: 'Update Firmware' }).tap();
  const flashing = page.getByRole('dialog', { name: 'Updating Firmware' });
  await flashing.waitFor();
  assert.equal(await flashing.getByRole('button', { name: 'Skip for Now' }).count(), 0);
  const failedFlash = page.getByRole('dialog', { name: 'Firmware Update Failed' });
  await failedFlash.getByRole('alert').getByText('STM32 did not respond.').waitFor();
  await failedFlash.getByRole('button', { name: 'Try Again' }).tap();
  await failedFlash.waitFor({ state: 'hidden' });
  await page.getByText('STM32 firmware updated successfully.', { exact: true }).waitFor();
  assert.equal(flashRequests, 2);
  await hardware.getByText('Firmware', { exact: true }).waitFor();
  const active = hardware.getByText('Active', { exact: true });
  assert.equal(await active.evaluate(element => getComputedStyle(element).color), 'rgb(134, 239, 172)');
  await closeSection(hardware);
  await openSection('Network & SSH');
  const network = page.getByRole('dialog', { name: 'Network & SSH' });
  await network.getByRole('button', { name: 'Change SSH Password' }).waitFor();
  assert.ok(await network.evaluate(element => {
    const [toggle, refresh, password] = [...element.querySelectorAll('.system-controls button')].map(button => button.getBoundingClientRect());
    return toggle.top === refresh.top && toggle.right <= refresh.left &&
      password.top >= toggle.bottom && password.left === toggle.left && password.right === refresh.right;
  }), 'Change SSH password must span the row below Disable SSH and Refresh IP');
  await network.getByText('192.168.1.42', { exact: true }).waitFor();
  const refresh = network.getByRole('button', { name: 'Refresh IP' });
  await refresh.tap();
  const address = network.getByText('192.168.1.105', { exact: true });
  await address.waitFor();
  await page.locator('.status-bar').waitFor();
  assert.ok(await network.evaluate(panel => {
    const address = panel.querySelector('.system-addresses');
    const style = getComputedStyle(address);
    const bounds = address.getBoundingClientRect();
    const [refresh, password] = [...panel.querySelectorAll('.system-controls button')].slice(1)
      .map(button => button.getBoundingClientRect());
    return style.textAlign === 'center' && style.fontFamily === getComputedStyle(panel).fontFamily &&
      parseFloat(style.fontSize) > parseFloat(getComputedStyle(panel).fontSize) &&
      refresh.bottom <= bounds.top && bounds.bottom <= password.top;
  }), 'The refreshed IP must stay visible between the button rows');
  assert.equal(await network.getByText('SSH turns off after restart.').count(), 1);
  await closeSection(network);
  await page.locator('.status-bar button').tap();
  const quickRefresh = system.getByRole('button', { name: 'Refresh IP' });
  await quickRefresh.getByText('192.168.1.105').waitFor();
  await page.route('**/api/wifi/ip', route => route.fulfill({ json: { ok: true, ipAddress: '192.168.1.106' } }));
  await quickRefresh.tap();
  await quickRefresh.getByText('192.168.1.106').waitFor();
  assert.equal(await network.count(), 0);
  await page.locator('.status-bar button').tap();
  const footer = page.getByRole('navigation', { name: 'System actions' });
  assert.deepEqual(await footer.getByRole('button').allTextContents(), ['Calibrate LEDs', 'Languages']);
  await footer.evaluate(element => Promise.all(element.getAnimations({ subtree: true }).map(animation => animation.finished)));
  assert.ok(await footer.evaluate(element => {
    const box = element.getBoundingClientRect();
    return box.bottom === innerHeight && [...element.querySelectorAll('button')].every(button => getComputedStyle(button).flexDirection === 'row');
  }));
  assert.ok(await system.evaluate(element => {
    const [os, launchpad] = [...element.querySelectorAll('.slide-heading')].map(node => node.getBoundingClientRect());
    const [audio, hardware, network] = [...element.querySelectorAll('.category-choice')].map(node => node.getBoundingClientRect());
    return os.top === launchpad.top && os.right <= launchpad.left &&
      audio.top > os.bottom && audio.top === hardware.top && hardware.top === network.top &&
      hardware.left >= audio.right && network.left >= hardware.right && element.scrollHeight <= element.clientHeight;
  }), 'Versions and settings must fit in two rows');
  await openSection('Audio');
  const low = options.getByRole('button', { name: '32 Frames (Default)', exact: true });
  const high = options.getByRole('button', { name: '64 Frames', exact: true });
  await page.waitForFunction(() => document.querySelector('.audio-buffer-options button')?.getAttribute('aria-pressed') === 'true');
  assert.equal(await options.getByRole('button').count(), 2);
  for (const button of [low, high]) {
    assert.ok(await button.evaluate(element => {
      const rect = element.getBoundingClientRect();
      return rect.height >= 44 && element.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2));
    }), `${width}x${height}: buffer option clipped or too small`);
  }
  assert.ok(await audio.locator('header').evaluate(header => {
    const title = header.querySelector('h2').getBoundingClientRect();
    const subtitle = header.querySelector('#jack-buffer-label').getBoundingClientRect();
    return subtitle.left >= title.right && subtitle.top < title.bottom;
  }), 'JACK buffer size must share the Audio heading row');
  const modes = audio.getByRole('group', { name: 'NAM mode' });
  assert.equal(await modes.getByRole('button').count(), 3);
  await modes.getByRole('button', { name: 'Lite', pressed: true }).waitFor();
  await modes.getByRole('button', { name: 'Single' }).tap();
  await modes.getByRole('button', { name: 'Single', pressed: true }).waitFor();
  assert.equal(namMode, 'single');
  assert.equal(await audio.getByText(/Shared by Houston|Applies when Houston/).count(), 0);
  await high.tap();
  await page.getByRole('progressbar', { name: 'Switching to 64 Frames' }).waitFor();
  await options.getByRole('button', { name: '64 Frames', pressed: true }).waitFor();
  if (process.env.AUDIO_BUFFER_SCREENSHOT_DIR) await page.screenshot({ path: path.join(process.env.AUDIO_BUFFER_SCREENSHOT_DIR, `audio-buffer-${width}x${height}.png`) });
  rejectSave = true;
  await low.tap();
  await audio.getByRole('alert').filter({ hasText: 'Unable to save JACK buffer size.' }).waitFor();
  assert.equal(await high.getAttribute('aria-pressed'), 'true');
  assert.ok(await audio.evaluate(element => {
    const pane = element.getBoundingClientRect();
    return element.scrollWidth <= element.clientWidth && element.scrollHeight <= element.clientHeight &&
      [...element.querySelectorAll('button')].every(button => {
        const box = button.getBoundingClientRect();
        const fontSize = parseFloat(getComputedStyle(button.querySelector('span')).fontSize);
        return Math.abs(box.height - 86.4) < 0.1 && Math.abs(fontSize - 34.56) < 0.1 &&
          box.top >= pane.top && box.bottom <= pane.bottom &&
          box.left >= pane.left && box.right <= pane.right;
      });
  }), `${width}x${height}: tile buttons must be the same height and fit without scrolling`);
  rejectSave = false;
  await low.tap();
  await options.getByRole('button', { name: '32 Frames (Default)', pressed: true }).waitFor();
  assert.deepEqual(writes, [64, 32, 32]);
  await closeSection(audio);
  await system.getByText('32 Frames, Single', { exact: true }).waitFor();
  await openSection('Hardware');
  await disableUart.tap();
  const inactive = hardware.getByText('Inactive', { exact: true });
  assert.equal(await inactive.evaluate(element => getComputedStyle(element).color), 'rgb(255, 127, 127)');
  await closeSection(hardware);
  await system.getByText('Inactive').waitFor();
  await footer.getByRole('button', { name: 'Languages' }).tap();
  const dialog = page.getByRole('dialog');
  const choices = dialog.locator('.language-choice');
  assert.equal(await choices.count(), 7);
  for (const choice of await choices.all()) {
    await choice.tap();
    const code = await choice.getAttribute('lang');
    assert.equal(await dialog.locator('.language-notice').getAttribute('lang'), code);
    assert.ok((await choice.boundingBox()).height >= 80);
    assert.equal(await choice.getAttribute('aria-pressed'), 'true');
    assert.equal(language, 'en');
  }
  assert.ok(await choices.locator('img').evaluateAll(images => images.every(img => img.complete && img.naturalWidth > 0)));
  assert.ok(await dialog.evaluate(el => el.scrollHeight <= el.clientHeight && el.scrollWidth <= el.clientWidth));
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).tap();
  await footer.getByRole('button', { name: 'Languages' }).tap();
  assert.equal(await dialog.getByRole('button', { name: 'English' }).getAttribute('aria-pressed'), 'true');
  await page.getByRole('dialog').getByRole('button', { name: 'Español' }).tap();
  await dialog.getByRole('button', { name: 'Aplicar', exact: true }).tap();
  await page.waitForFunction(() => document.documentElement.lang === 'es');
  const groups = page.getByRole('navigation', { name: 'Secciones de Launchpad' });
  await groups.getByRole('button', { name: 'Sistema', exact: true }).tap();
  await page.getByRole('navigation', { name: 'Páginas de Sistema' }).getByRole('button', { name: 'Sistema', exact: true }).tap();
  const nextPreview = () => page.waitForRequest(request => request.url().includes('/api/system/led-calibration')
    && request.method() === 'POST' && request.postDataJSON().action === 'preview');
  let previewRequest = nextPreview();
  await page.getByRole('button', { name: 'Calibrar LED', exact: true }).tap();
  assert.deepEqual((await previewRequest).postDataJSON().palette, [palette[0], '#000000', '#000000', '#000000', '#000000']);
  previewRequest = nextPreview();
  await page.locator('.led-slot').nth(3).tap();
  assert.deepEqual((await previewRequest).postDataJSON().palette, ['#000000', '#000000', '#000000', palette[3], '#000000']);
  const redSlider = page.locator('.led-channel[data-channel="red"] input');
  const previousRed = await redSlider.inputValue();
  const sliderBox = await redSlider.boundingBox();
  await page.touchscreen.tap(sliderBox.x + sliderBox.width * 0.8, sliderBox.y + sliderBox.height / 2);
  assert.notEqual(await redSlider.inputValue(), previousRed);
  await page.getByRole('button', { name: 'Configuraciones', exact: true }).tap();
  const stepper = page.getByRole('group', { name: 'Configuración para Cargar' });
  for (const name of ['Todo Blanco', 'Protanopia', 'Deuteranopia', 'Tritanopia', 'Escala de Grises']) {
    await stepper.getByRole('button').last().tap();
    await stepper.getByText(name, { exact: true }).waitFor();
    await page.getByRole('button', { name: 'Cargar Colores' }).tap();
  }
  previewRequest = nextPreview();
  await page.locator('.led-slot').nth(4).tap();
  const greyPreview = (await previewRequest).postDataJSON();
  assert.equal(greyPreview.paletteMode, 'direct');
  assert.deepEqual(greyPreview.palette, ['#000000', '#000000', '#000000', '#000000', '#FFFFFF']);
  await page.getByRole('button', { name: 'Configuraciones', exact: true }).tap();
  const name = page.getByRole('textbox');
  await name.tap();
  const keyboard = page.locator('.osk-root--visible');
  await keyboard.getByRole('button', { name: /^ñ$/i }).tap();
  await keyboard.getByRole('button', { name: 'ÁÉÍ' }).tap();
  await keyboard.getByRole('button', { name: /^ü$/i }).tap();
  assert.match(await name.inputValue(), /^ñü$/i);
  const key = await keyboard.getByRole('button', { name: /^á$/i }).boundingBox();
  assert.ok(Math.abs(key.width - key.height) <= 1);
  const last = await keyboard.getByRole('button').last().boundingBox();
  assert.equal(last.x + last.width, width);
  assert.equal(last.y + last.height, height);
  await keyboard.getByRole('button', { name: 'OCULTAR' }).tap();
  await page.getByRole('button', { name: 'Guardar y Aplicar' }).tap();
  await page.getByRole('button', { name: 'Idiomas' }).waitFor();
  assert.deepEqual(savedProfile.palette, ['#FFFFFF', '#BFBFBF', '#808080', '#404040', '#000000']);
  assert.equal(savedProfile.paletteMode, 'greyscale');
  assert.match(savedProfile.profileName, /^ñü$/i);
  await page.getByRole('button', { name: 'Idiomas' }).tap();
  await page.getByRole('dialog').getByRole('button', { name: 'English' }).tap();
  await dialog.getByRole('button', { name: 'Apply', exact: true }).tap();
  await page.waitForFunction(() => document.documentElement.lang === 'en');
  const newLocales = [
    { code: 'pt', name: 'Português', system: 'Sistema', title: 'Idiomas', apply: 'Aplicar', accent: 'ÃÇ', letter: 'ã' },
    { code: 'fr', name: 'Français', system: 'Système', title: 'Langues', apply: 'Appliquer', accent: 'ÉÇ', letter: 'œ' },
    { code: 'de', name: 'Deutsch', system: 'System', title: 'Sprachen', apply: 'Übernehmen', accent: 'ÄÖÜ', letter: 'ß' },
    { code: 'nl', name: 'Nederlands', system: 'Systeem', title: 'Talen', apply: 'Toepassen', accent: 'ËÏ', letter: 'ë' },
    { code: 'ro', name: 'Română', system: 'Sistem', title: 'Limbi', apply: 'Aplică', accent: 'ĂȘȚ', letter: 'ț' },
  ];
  let systemLabel = 'System';
  let languageLabel = 'Languages';
  for (const locale of newLocales) {
    await page.locator('.top-nav-groups').getByRole('button', { name: systemLabel, exact: true }).tap();
    await page.locator('.category-choices').getByRole('button', { name: systemLabel, exact: true }).tap();
    await page.getByRole('button', { name: languageLabel, exact: true }).tap();
    await dialog.getByRole('button', { name: locale.name, exact: true }).tap();
    await dialog.getByRole('button', { name: locale.apply, exact: true }).tap();
    await page.waitForFunction(code => document.documentElement.lang === code, locale.code);
    assert.equal(language, locale.code);
    await page.locator('.top-nav-groups').getByRole('button', { name: locale.system, exact: true }).waitFor();
    // Exercise the real packaged keyboard with an independent draft input.
    // This leaves device configuration untouched between locale checks.
    await page.evaluate(() => {
      const draft = document.createElement('input');
      draft.id = 'locale-test-input';
      document.body.append(draft);
      draft.focus();
    });
    await keyboard.getByRole('button', { name: locale.accent, exact: true }).tap();
    await keyboard.getByRole('button', { name: locale.letter, exact: true }).tap();
    assert.equal(await page.locator('#locale-test-input').inputValue(), locale.letter);
    await page.locator('#locale-test-input').evaluate(input => { input.blur(); input.remove(); });
    systemLabel = locale.system;
    languageLabel = locale.title;
  }
  await context.close();
  console.log('System page layout and JACK buffer settings passed at 1560x720.');
} finally {
  await browser?.close();
  await new Promise(resolve => server.close(resolve));
}
