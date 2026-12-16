import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import vm from 'node:vm';

const source = await readFile(new URL('../../webkiosk/dismiss_extension/background.js', import.meta.url), 'utf8');

function navigationHarness() {
  const requests = [];
  let committed;
  const context = vm.createContext({
    URL,
    fetch: async (url, options) => {
      requests.push({ url, body: JSON.parse(options?.body || '{}') });
      return { ok: true, json: async () => ({ ok: true }) };
    },
    chrome: {
      runtime: { onMessage: { addListener() {} } },
      webNavigation: {
        onBeforeNavigate: { addListener() {} },
        onCommitted: { addListener(listener) { committed = listener; } },
        onCompleted: { addListener() {} },
        onHistoryStateUpdated: { addListener() {} },
      },
    },
  });
  vm.runInContext(source, context);
  requests.length = 0;
  return { committed, requests };
}

test('Back to Launchpad releases website storage even when the page is restored from cache', () => {
  for (const url of ['http://127.0.0.1:8764/', 'http://localhost:8764/#websites']) {
    const { committed, requests } = navigationHarness();
    committed({ frameId: 0, url, transitionQualifiers: ['forward_back'] });
    const home = requests.filter(request => request.url.endsWith('/api/kiosk/home'));
    assert.equal(home.length, 1);
    assert.equal(home[0].body.source, 'browser-navigation');
    assert.equal(home[0].body.url, url);
  }
});

test('website history navigation keeps supervision alive without releasing its storage', () => {
  const { committed, requests } = navigationHarness();
  committed({ frameId: 0, url: 'https://example.com/previous', transitionQualifiers: ['forward_back'] });
  assert.equal(requests.some(request => request.url.endsWith('/api/kiosk/home')), false);
  assert.equal(requests.some(request => request.body.event === 'runtime_heartbeat'), true);
});

test('iframes, lookalike origins and malformed URLs cannot signal a return to Launchpad', () => {
  const { committed, requests } = navigationHarness();
  for (const details of [
    { frameId: 1, url: 'http://127.0.0.1:8764/' },
    { frameId: 0, url: 'http://127.0.0.1:87640/' },
    { frameId: 0, url: 'http://localhost:8764@example.com/' },
    { frameId: 0, url: 'http://localhost.example:8764/' },
    { frameId: 0, url: 'not a URL' },
  ]) committed(details);
  assert.equal(requests.some(request => request.url.endsWith('/api/kiosk/home')), false);
});

test('site-created windows stay in the kiosk and preserve the original tab', () => {
  for (const canMove of [true, false]) {
    let created;
    const calls = [];
    const runtime = { onMessage: { addListener() {} } };
    const context = vm.createContext({
      URL,
      fetch: async () => ({ ok: true, json: async () => ({ ok: true }) }),
      chrome: {
        runtime,
        webNavigation: {
          onCreatedNavigationTarget: { addListener(listener) { created = listener; } },
          onBeforeNavigate: { addListener() {} },
          onCommitted: { addListener() {} },
          onCompleted: { addListener() {} },
          onHistoryStateUpdated: { addListener() {} },
        },
        tabs: {
          get(id, callback) { callback({ id, windowId: id === 1 ? 10 : 20 }); },
          move(id, options, callback) {
            calls.push(['move', id, options.windowId]);
            runtime.lastError = canMove ? undefined : { message: 'Cannot move popup' };
            callback(canMove ? { id } : undefined);
            runtime.lastError = undefined;
          },
          update(id, options, callback) { calls.push(['activate', id, options.active]); callback(); },
        },
        windows: {
          update(id, options, callback) { calls.push(['window', id, options.state || options.focused]); callback(); },
        },
      },
    });
    vm.runInContext(source, context);
    created({ sourceTabId: 1, tabId: 2 });
    assert.deepEqual(calls.slice(0, 2), [['window', 20, 'fullscreen'], ['move', 2, 10]]);
    assert.equal(calls.some(call => call[0] === 'activate'), canMove);
  }
});
