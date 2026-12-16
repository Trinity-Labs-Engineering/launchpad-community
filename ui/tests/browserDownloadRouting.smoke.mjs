// Optional real-Chromium regression. Uses the workspace's installed Playwright;
// override PLAYWRIGHT_MODULE / CHROMIUM_BIN when running outside Artemis.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs/promises';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '../../../houston/ui/node_modules/playwright');
const root = fileURLToPath(new URL('../../', import.meta.url));
const temporary = await fs.mkdtemp(path.join(os.tmpdir(), 'launchpad-download-upgrade-'));
const source = path.join(temporary, 'source');
const profile = path.join(temporary, 'profile');
const downloads = path.join(temporary, 'user');
const python = (code, args = [], env = {}) => execFileSync(process.env.PYTHON_BIN || 'python3', ['-c', code, ...args], {
  cwd: root, env: { ...process.env, ...env }, encoding: 'utf8',
}).trim();
let context;
try {
  await fs.cp(path.join(root, 'webkiosk/dismiss_extension'), source, { recursive: true });
  const backgroundPath = path.join(source, 'background.js');
  // Exercise real download APIs without controlling the live device's audio/UI.
  const fixedBackground = 'globalThis.fetch = async () => new Response(JSON.stringify({ok:false}));\n'
    + await fs.readFile(backgroundPath, 'utf8');
  await fs.writeFile(backgroundPath, fixedBackground.replace('Downloads/tone3000-web', 'Downloads/.tone3000-web'));
  await fs.mkdir(path.join(profile, 'Default'), { recursive: true });
  await fs.mkdir(downloads);
  await fs.writeFile(path.join(profile, 'Default/Preferences'), JSON.stringify({ download: {
    default_directory: downloads, prompt_for_download: false,
  } }));
  const fixture = python("import base64,io,wave,zipfile; audio=io.BytesIO(); w=wave.open(audio,'wb'); w.setparams((1,2,48000,0,'NONE','not compressed')); w.writeframes(b'\\0\\0'*16); w.close(); output=io.BytesIO(); z=zipfile.ZipFile(output,'w'); z.writestr('fixture.wav',audio.getvalue()); z.close(); print(base64.b64encode(output.getvalue()).decode())");
  const prepare = () => python('from pathlib import Path; import sys; from webkiosk.browser_extension import prepare_kiosk_extension; print(prepare_kiosk_extension(Path(sys.argv[1]),Path(sys.argv[2])))', [source, profile]);
  async function launch() {
    const extension = prepare();
    context = await chromium.launchPersistentContext(profile, {
      executablePath: process.env.CHROMIUM_BIN || '/usr/bin/chromium', headless: true,
      acceptDownloads: true, downloadsPath: downloads,
      args: ['--no-sandbox', `--load-extension=${extension}`, `--disable-extensions-except=${extension}`],
    });
    const browserSession = await context.browser().newBrowserCDPSession();
    // Playwright's allowAndName bypasses suggested filenames, hiding this bug.
    await browserSession.send('Browser.setDownloadBehavior', { behavior: 'default' });
    await context.route('https://www.tone3000.com/**', route => route.fulfill({ contentType: 'text/html', body: '<html><body>Offline download fixture</body></html>' }));
    const page = await context.newPage();
    await page.goto('https://www.tone3000.com/routing-test');
    const worker = context.serviceWorkers()[0] || await context.waitForEvent('serviceworker', { timeout: 10000 }).catch(async error => {
      const diagnostics = await context.newPage();
      await diagnostics.goto('chrome://extensions/');
      const info = await diagnostics.evaluate(() => new Promise(resolve => chrome.developerPrivate.getExtensionsInfo({ includeDisabled: true, includeTerminated: true }, resolve)));
      console.error(JSON.stringify(info.map(({ id, version, views, runtimeErrors, manifestErrors }) => ({ id, version, views, runtimeErrors, manifestErrors })), null, 2));
      console.error(await browserSession.send('Target.getTargets'));
      throw error;
    });
    return { page, worker };
  }
  async function download(page, filename, expectedDirectory) {
    await page.evaluate(({ fixture, filename }) => {
      const link = document.createElement('a');
      link.href = URL.createObjectURL(new Blob([Uint8Array.from(atob(fixture), c => c.charCodeAt(0))], { type: 'application/zip' }));
      link.download = filename;
      link.click();
    }, { fixture, filename });
    const expected = path.join(downloads, expectedDirectory, filename);
    for (let attempt = 0; attempt < 100; attempt++) {
      try {
        assert.deepEqual(await fs.readFile(expected), Buffer.from(fixture, 'base64'));
        return;
      } catch {
        await new Promise(resolve => setTimeout(resolve, 100));
      }
    }
    assert.fail(`Download did not reach ${expected}`);
  }

  let { page, worker } = await launch();
  await worker.evaluate(() => chrome.storage.local.set({ upgradeFixture: 'preserved' }));
  await context.addCookies([{ name: 'upgradeFixture', value: 'preserved', domain: 'www.tone3000.com', path: '/', expires: Date.now() / 1000 + 3600 }]);
  await download(page, 'before-upgrade.zip', '');
  await context.close();
  context = null;
  await fs.writeFile(backgroundPath, fixedBackground);
  ({ page, worker } = await launch());
  assert.equal((await worker.evaluate(() => chrome.storage.local.get('upgradeFixture'))).upgradeFixture, 'preserved');
  assert.ok((await context.cookies()).some(cookie => cookie.name === 'upgradeFixture' && cookie.value === 'preserved'));
  await download(page, 'after-upgrade.zip', 'Downloads/tone3000-web');
  const session = await context.newCDPSession(page);
  await session.send('ServiceWorker.enable');
  await session.send('ServiceWorker.stopAllWorkers');
  await download(page, 'after-worker-restart.zip', 'Downloads/tone3000-web');
  await context.close();
  context = null;
  ({ page } = await launch());
  await download(page, 'after-browser-restart.zip', 'Downloads/tone3000-web');

  const result = JSON.parse(python(`
import json
from unittest.mock import patch
from webkiosk.download_routing import normalize_downloads_once
from webkiosk.file_manager import RestrictedFileManager
with patch('webkiosk.download_routing.append_json_log'):
    count=normalize_downloads_once(min_age_seconds=0)
entries=RestrictedFileManager().asset_library('ir')['entries']
print(json.dumps({'imported':count,'visible':len(entries)}))
`, [], {
    LAUNCHPAD_USER_FILES_ROOT: downloads, LAUNCHPAD_BROWSER_DOWNLOAD_ROOT: downloads,
    LAUNCHPAD_USER_DOWNLOADS_DIR: path.join(downloads, 'Downloads'),
    LAUNCHPAD_USER_IMPORTS_DIR: path.join(downloads, 'Imports'),
    LAUNCHPAD_HOUSTON_DATA_DIR: path.join(temporary, 'data'),
    LAUNCHPAD_HOUSTON_DOWNLOADS_DIR: path.join(temporary, 'data/Downloads'),
  }));
  assert.deepEqual(result, { imported: 3, visible: 3 });
  console.log('PASS: existing-profile upgrade, worker wake, browser restart, retained sign-in/storage, and ZIP-to-IR-library import');
} finally {
  await context?.close();
  await fs.rm(temporary, { recursive: true, force: true });
}
