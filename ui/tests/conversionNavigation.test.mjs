import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import ts from 'typescript';
const source = await readFile(new URL('../src/conversionNavigation.ts', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } });
const { titleTapSequence } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputText).toString('base64')}`);

test('ten rapid taps unlock exactly once, nine do not', () => {
  let taps = [];
  for (let i = 0; i < 10; i++) {
    const result = titleTapSequence(taps, i * 200);
    assert.equal(result.unlock, i === 9);
    taps = result.taps;
  }
  assert.deepEqual(taps, []);
});
test('slow taps and interrupted sequences do not unlock', () => {
  let taps = [];
  for (let i = 0; i < 20; i++) {
    const next = titleTapSequence(taps, i * 700);
    assert.equal(next.unlock, false);
    taps = next.taps;
  }
  assert.equal(titleTapSequence([0, 100, 200], 900).taps.length, 1);
});
