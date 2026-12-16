// Run after npm run build, with CHROMIUM_BIN set if needed.
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '../../../houston/ui/node_modules/playwright');
const dist = fileURLToPath(new URL('../dist', import.meta.url));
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
  for (const key of ['setup','configured','terminal', 'btop', 'files']) {
    const width=1560,height=720;
    const entry = {key, title: key, installed:false, canInstall:true, available:true, actions:['install']};
    let configured = key === 'files' || key === 'configured';
    let attempts = 0;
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
      if (endpoint === '/api/system/ssh/setup-password') {
        assert.match(route.request().postDataJSON().password, /^q{6}$/i);
        configured = true;
        body = { ok: true, ssh: {passwordConfigured:true, enabled: false} };
      }
      if (['/api/terminal/start','/api/package-session/start'].includes(endpoint)) {
        attempts++;
        if (!configured) return route.fulfill({ status:409, json:{devicePasswordRequired:true, message:'Set a device password first.'} });
      }
      if (endpoint === '/api/system/led-calibration') body = {palette: [], defaults:{palette:[]}, paletteMode:'direct'};
      if (endpoint === '/api/system/nam-mode') body = {mode:'legacy'};
      if (endpoint === '/api/system/ssh') body = {ssh:{passwordConfigured:configured}};
      if (endpoint === '/api/wifi') body = {networks:[], status:{connected:false, ssid:'', ipAddress:''}};
      if (endpoint === '/api/packages') body = {ok: true, packages: [entry]};
      if (endpoint === '/api/package-session/start') {inputs.push(route.request().postDataJSON());body={ok:false,message:'Test endpoint'};}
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
    if (key === 'setup' || key === 'configured') {
      await page.goto(`http://127.0.0.1:${server.address().port}/index.html?device=setup`);
      const next = () => page.getByRole('button',{name:/^Continue/}).tap();
      await next();
      await page.getByText('Wi-Fi Connection').waitFor();
      await next();
      await page.getByRole('group',{name:'NAM Mode'}).waitFor();
      await next();
      if (!configured) await page.getByRole('button',{name:'Set Up Later'}).tap();
      await page.getByRole('button',{name:'Open My Pedalboard'}).waitFor();
      await page.close();
      console.log('PASS first boot',key);
      continue;
    }
    await page.goto(`http://127.0.0.1:${server.address().port}`);
    try {
      if (key === 'terminal') {
        await page.getByRole('button', { name: 'Run Terminal' }).tap();
      } else {
        await page.getByRole('button', {name:'Apps', exact:true}).first().tap();
        await page.getByText('Packages', {exact:true}).first().tap();
        await page.getByRole('button',{name:'Install',exact:true}).first().tap();
        await page.getByRole('button',{name:/Proceed/}).tap();
      }
      if (!configured) {
        const dialog = page.getByRole('dialog',{name:'Set Device Password'});
        await dialog.waitFor();
        const fields = dialog.locator('input');
        for (const index of [0,1]) {
          await fields.nth(index).tap();
          const q = page.getByRole('button',{ name:/^q$/i });
          for (let i=0;i<6;i++) await q.tap();
        }
        await dialog.getByRole('button',{name:'Save Password'}).tap();
        await dialog.waitFor({state:'hidden'});
      }
      if (key==='terminal') await page.locator('.terminal-app').waitFor();
      else {
        await page.waitForTimeout(500);
        assert.equal(inputs[0].key,key);
        assert.equal(inputs[0].action,'install');
      }
      assert.equal(attempts, key==='files'?1:2);
      console.log('PASS 1560x720 touch',key);
    }catch(error){console.log((await page.locator('body').innerText()).slice(-400));throw error;}
    await page.close();
  }
} finally { await browser?.close(); server.close(); }
