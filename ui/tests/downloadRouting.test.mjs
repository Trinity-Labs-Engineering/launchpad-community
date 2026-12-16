import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import vm from 'node:vm';

const source = await readFile(new URL('../../webkiosk/dismiss_extension/background.js', import.meta.url), 'utf8');
let determineFilename;
const context = vm.createContext({
  URL,
  fetch: async () => { throw new Error('Launchpad unavailable'); },
  chrome: {
    runtime: { onMessage: { addListener() {} } },
    downloads: { onDeterminingFilename: { addListener(listener) { determineFilename = listener; } } },
  },
});
vm.runInContext(source, context);

function routed(item) {
  const suggestions = [];
  assert.equal(determineFilename(item, (value) => suggestions.push(value)), false);
  assert.equal(suggestions.length, 1, 'downloads always continue synchronously');
  assert.equal(suggestions[0].conflictAction, 'uniquify');
  return suggestions[0].filename;
}

test('Tone3000 direct, redirected CDN and blob assets use the provenance inbox', () => {
  for (const item of [
    { filename: 'amp.nam', url: 'https://tone3000.com/download/amp' },
    { filename: 'pack.zip', url: 'https://www.tone3000.com/download', finalUrl: 'https://cdn.example.com/pack' },
    { filename: 'cab.wav', url: 'https://cdn.example.com/cab', referrer: 'https://tone3000.com/tones/cab' },
    { filename: 'amp.nam', url: 'blob:https://tone3000.com/unique-id' },
    { filename: 'cab.FLAC', url: 'https://assets.TONE3000.com./cab' },
  ]) {
    assert.equal(routed(item), `Downloads/tone3000-web/${item.filename}`);
  }
});

test('unrelated sites, unknown origins and host lookalikes retain the existing routes', () => {
  for (const url of [
    'https://other.example/tone3000.com',
    'https://tone3000.com.example/amp.nam',
    'https://eviltone3000.com/amp.nam',
    'https://tone3000.com@other.example/amp.nam',
    'file://tone3000.com/amp.nam',
    'not a url',
    '',
  ]) {
    assert.equal(routed({ filename: 'amp.nam', url }), 'Imports/NAM/amp.nam');
  }
  assert.equal(routed({ filename: 'pack.zip' }), 'Imports/pack.zip');
  assert.equal(routed({ filename: 'cab.wav' }), 'Imports/IR/cab.wav');
  assert.equal(routed({ filename: 'notes.pdf', referrer: 'https://tone3000.com' }), 'Downloads/notes.pdf');
});

test('provenance routing keeps sanitisation and works while the local API is unavailable', () => {
  assert.equal(routed({ filename: '../../.amp:?.nam', referrer: 'https://tone3000.com' }),
    'Downloads/tone3000-web/amp_.nam');
});

test('suggested download directories are portable Chromium path components', () => {
  for (const filename of ['amp.nam', 'cab.wav', 'pack.zip', 'notes.pdf']) {
    for (const referrer of ['https://www.tone3000.com', 'https://example.com']) {
      const directories = routed({ filename, referrer }).split('/').slice(0, -1);
      for (const directory of directories) {
        // Chrome's IsSafePortableRelativePath rejects leading dots, including
        // hidden folders, and falls back to a filename at the download root.
        assert.match(directory, /^[^.\s][^<>:"\\|?*]*[^.\s]$/);
      }
    }
  }
});
