import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import vm from 'node:vm';

const source = await readFile(new URL('../../webkiosk/dismiss_extension/background.js', import.meta.url), 'utf8');

function harness(search) {
  let message, created, changed;
  const notified = [];
  const context = vm.createContext({
    URL,
    fetch: async () => ({ ok: true, json: async () => ({ ok: true }) }),
    chrome: {
      runtime: { onMessage: { addListener(listener) { message = listener; } } },
      downloads: {
        search,
        onDeterminingFilename: { addListener() {} },
        onCreated: { addListener(listener) { created = listener; } },
        onChanged: { addListener(listener) { changed = listener; } },
      },
      tabs: {
        query(_query, callback) { callback([{ id: 42 }]); },
        sendMessage(id, payload, options, callback) { notified.push({ id, payload, options }); callback(); },
      },
    },
  });
  vm.runInContext(source, context);
  return {
    snapshot: () => new Promise(resolve => assert.equal(message({ type: 'launchpad-download-status' }, { tab: { id: 42 } }, resolve), true)),
    created: (...args) => created(...args), changed: (...args) => changed(...args), notified,
  };
}

test('snapshots recover progress and completed files from Chromium after a worker restart', async () => {
  const search = async query => query.state ? [
    { id: 1, filename: '/tmp/old.nam', state: 'in_progress', bytesReceived: 20, totalBytes: 100 },
    { id: 2, filename: '/tmp/new.wav', state: 'in_progress', bytesReceived: 75, totalBytes: 100 },
  ] : [
    { id: 2, filename: '/tmp/new.wav', state: 'in_progress', bytesReceived: 50, totalBytes: 100 },
    { id: 3, filename: '/tmp/finished.zip', state: 'complete', bytesReceived: 100, totalBytes: 100 },
  ];
  for (let restart = 0; restart < 2; restart++) {
    const result = await harness(search).snapshot();
    assert.equal(result.ok, true);
    assert.equal(result.downloads.length, 3);
    assert.equal(result.downloads.find(item => item.id === 2).bytesReceived, 75);
    assert.equal(result.downloads.find(item => item.id === 3).state, 'complete');
    assert.equal(result.downloads.find(item => item.id === 1).filename, 'old.nam');
  }
});

test('failed download queries cannot masquerade as successful completion', async () => {
  const result = await harness(async () => { throw new Error('unavailable'); }).snapshot();
  assert.equal(result.ok, false);
  assert.equal(result.downloads.length, 0);
});

test('start, pause and finish events request immediate top-frame status updates', () => {
  const api = harness(async () => []);
  api.created({ id: 1, filename: 'amp.nam' });
  api.changed({ id: 1, paused: { current: true } });
  api.changed({ id: 1, state: { current: 'complete' } });
  assert.equal(api.notified.length, 3);
  for (const notification of api.notified) {
    assert.equal(notification.id, 42);
    assert.equal(notification.options.frameId, 0);
    assert.equal(notification.payload.type, 'launchpad-download-status');
  }
});
