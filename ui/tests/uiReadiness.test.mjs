import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/uiReadiness.ts', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } });
const { startUiReadinessReporting } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputText).toString('base64')}`);

function fakeWindow() {
  let nextId = 0;
  const frames = new Map();
  const timers = new Map();
  globalThis.window = {
    requestAnimationFrame(callback) { const id = ++nextId; frames.set(id, callback); return id; },
    cancelAnimationFrame(id) { frames.delete(id); },
    setTimeout(callback) { const id = ++nextId; timers.set(id, callback); return id; },
    clearTimeout(id) { timers.delete(id); },
  };
  return {
    frames, timers,
    frame() { const pending = [...frames.values()]; frames.clear(); pending.forEach((callback) => callback()); },
    timer() { const pending = [...timers.values()]; timers.clear(); pending.forEach((callback) => callback()); },
  };
}

test('readiness waits until the loaded controls have painted', async () => {
  const clock = fakeWindow();
  let calls = 0;
  const stop = startUiReadinessReporting(async () => { calls++; return { ok: true }; });
  assert.equal(calls, 0);
  clock.frame();
  assert.equal(calls, 0);
  clock.frame();
  await Promise.resolve();
  assert.equal(calls, 1);
  assert.equal(clock.timers.size, 0);
  stop();
});

test('a lost callback retries, then stops after acceptance', async () => {
  const clock = fakeWindow();
  let calls = 0;
  const stop = startUiReadinessReporting(async () => {
    calls++;
    if (calls === 1) throw new Error('connection reset');
    return { ok: calls > 2 };
  });
  clock.frame(); clock.frame();
  await Promise.resolve();
  assert.equal(clock.timers.size, 1);
  clock.timer();
  await Promise.resolve();
  assert.equal(clock.timers.size, 1);
  clock.timer();
  await Promise.resolve();
  assert.equal(calls, 3);
  assert.equal(clock.timers.size, 0);
  stop();
});

test('StrictMode cleanup cancels the first attempt without suppressing remount readiness', async () => {
  const clock = fakeWindow();
  let calls = 0;
  const report = async () => { calls++; return { ok: true }; };
  startUiReadinessReporting(report)();
  clock.frame(); clock.frame();
  assert.equal(calls, 0);
  const stop = startUiReadinessReporting(report);
  clock.frame(); clock.frame();
  await Promise.resolve();
  assert.equal(calls, 1);
  stop();
});

test('an unmounted page never retries a failed in-flight request', async () => {
  const clock = fakeWindow();
  let reject;
  const stop = startUiReadinessReporting(() => new Promise((_resolve, fail) => { reject = fail; }));
  clock.frame(); clock.frame();
  stop();
  reject(new Error('cancelled page'));
  await Promise.resolve();
  assert.equal(clock.timers.size, 0);
});
