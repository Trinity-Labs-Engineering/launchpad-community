import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import vm from 'node:vm';

const source = await readFile(new URL('../../webkiosk/dismiss_extension/background.js', import.meta.url), 'utf8');

test('Chromium applies and reports automatic per-tab page zoom', async () => {
  let listener;
  let zoom = 1.25;
  const calls = [];
  const context = vm.createContext({
    URL,
    fetch: async () => ({ ok: true, json: async () => ({ ok: true }) }),
    chrome: {
      runtime: { onMessage: { addListener(value) { listener = value; } } },
      tabs: {
        getZoom(_id, callback) { callback(zoom); },
        setZoomSettings(id, settings, callback) { calls.push(['settings', id, settings]); callback(); },
        setZoom(id, value, callback) { calls.push(['zoom', id, value]); zoom = value; callback(); },
      },
    },
  });
  vm.runInContext(source, context);
  const response = await new Promise(resolve => {
    assert.equal(listener({ type: 'launchpad-kiosk-zoom', action: 'set', value: 2 }, { tab: { id: 17 } }, resolve), true);
  });
  assert.deepEqual(JSON.parse(JSON.stringify(calls[0])), ['settings', 17, { mode: 'automatic', scope: 'per-tab' }]);
  assert.deepEqual(calls[1], ['zoom', 17, 2]);
  assert.deepEqual(JSON.parse(JSON.stringify(response)), { ok: true, zoom: 2 });
});
