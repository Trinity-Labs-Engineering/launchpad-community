import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/oskOwnership.ts', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } });
const { claimOnScreenKeyboard, isLaunchpadOrigin } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputText).toString('base64')}`);

test('the injected web-kiosk keyboard stays off Launchpad pages', () => {
  assert.equal(isLaunchpadOrigin('http://127.0.0.1:8764'), true);
  assert.equal(isLaunchpadOrigin('http://localhost:8764'), true);
  assert.equal(isLaunchpadOrigin('https://127.0.0.1:8764'), false);
  assert.equal(isLaunchpadOrigin('http://127.0.0.1.example:8764'), false);
  assert.equal(isLaunchpadOrigin('https://www.tone3000.com'), false);
});

test('only one keyboard can claim a page', () => {
  const page = {};
  assert.equal(claimOnScreenKeyboard(page), true);
  assert.equal(claimOnScreenKeyboard(page), false);
  assert.equal(page.__artemisSharedOnScreenKeyboard, true);
});
