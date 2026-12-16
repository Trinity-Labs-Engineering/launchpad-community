import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import vm from 'node:vm';

const context = vm.createContext({ URL });
vm.runInContext(await readFile(new URL('../../webkiosk/dismiss_extension/browser-utils.js', import.meta.url), 'utf8'), context);
const { addressUrl, downloadProgress, downloadFailureAdvice } = context.LaunchpadBrowserUtils;

test('address input preserves paths, queries and fragments and accepts bare/local hosts', () => {
  for (const [input, expected] of [
    [' https://Example.com/Case?q=Mix#part ', 'https://example.com/Case?q=Mix#part'],
    ['example.com/Case?q=Mix#part', 'https://example.com/Case?q=Mix#part'],
    ['//example.com/path', 'https://example.com/path'],
    ['example.com:8443/path', 'https://example.com:8443/path'],
    ['localhost:8764', 'http://localhost:8764/'],
    ['192.168.1.10:8080/path', 'http://192.168.1.10:8080/path'],
    ['[::1]:8080', 'http://[::1]:8080/'],
    ['guitar amp captures', 'https://www.google.com/search?q=guitar%20amp%20captures'],
  ]) assert.equal(addressUrl(input), expected);
});

test('empty, malformed and executable address schemes do not navigate', () => {
  for (const value of ['', '  ', 'javascript:alert(1)', 'data:text/html,x', 'file:///etc/passwd', 'chrome://settings', 'https://', 'https://exa mple.com', 'https://user:pass@example.com']) {
    assert.throws(() => addressUrl(value));
  }
});

test('progress uses actual bytes across concurrent files and only Chromium can declare completion', () => {
  const progress = downloadProgress([
    { state: 'in_progress', totalBytes: 100, bytesReceived: 100 },
    { state: 'in_progress', totalBytes: 300, bytesReceived: 100 },
    { state: 'complete', totalBytes: 1000, bytesReceived: 1000 },
  ]);
  assert.equal(progress.active.length, 2);
  assert.equal(progress.percent, 50);
  assert.equal(downloadProgress([{ state: 'in_progress', totalBytes: 100, bytesReceived: 100 }]).percent, 99);
  assert.equal(downloadProgress([{ state: 'complete', totalBytes: 100, bytesReceived: 100 }]).active.length, 0);
});

test('unknown sizes stay indeterminate and paused files remain active', () => {
  const progress = downloadProgress([
    { state: 'in_progress', totalBytes: -1, bytesReceived: 200, paused: true },
    { state: 'in_progress', totalBytes: 500, bytesReceived: 100, paused: true },
    { state: 'interrupted', totalBytes: 100, bytesReceived: 20 },
  ]);
  assert.equal(progress.percent, null);
  assert.equal(progress.received, 300);
  assert.equal(progress.paused, true);
  assert.equal(progress.active.length, 2);
});

test('interrupted downloads offer advice suited to the failure', () => {
  assert.match(downloadFailureAdvice('NETWORK_FAILED'), /connection/i);
  assert.match(downloadFailureAdvice('FILE_NO_SPACE'), /storage/i);
  assert.match(downloadFailureAdvice('SERVER_FAILED'), /server/i);
  assert.match(downloadFailureAdvice('UNKNOWN'), /try downloading again/i);
  assert.match(downloadFailureAdvice('USER_CANCELED'), /cancelled/i);
});
