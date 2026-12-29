import { test } from 'node:test';
import assert from 'node:assert/strict';

// The page's own requests to the driver: list, read, save, run.
const { createFsClient, FILE_OP_TIMEOUT_MS } = await import('../src/features/code/state/fsClient.js');

function fakeTimers() {
  let now = 0;
  let next = 1;
  const pending = new Map();
  return {
    setTimeout(fn, ms) { const id = next++; pending.set(id, { at: now + ms, fn }); return id; },
    clearTimeout(id) { pending.delete(id); },
    advance(ms) {
      now += ms;
      for (const [id, t] of [...pending]) if (t.at <= now) { pending.delete(id); t.fn(); }
    },
  };
}

function setup() {
  const sent = [];
  const timers = fakeTimers();
  let n = 0;
  const fs = createFsClient({ send: (type, payload) => sent.push({ type, payload }), newId: () => `ui-${++n}`, timers });
  const reply = (callId, payload) => fs.handle({ type: 'tool.result', payload: { call_id: callId, ...payload } });
  return { fs, sent, timers, reply };
}

test('a request goes out as tool.request with a ui- id and resolves with the data', async () => {
  const { fs, sent, reply } = setup();
  const p = fs.request('read_file', { path: 'a.py' });
  assert.equal(p.callId, 'ui-1');
  assert.deepEqual(sent, [{ type: 'tool.request', payload: { call_id: 'ui-1', op: 'read_file', args: { path: 'a.py' } } }]);
  assert.equal(reply('ui-1', { ok: true, data: { content: 'x' } }), true);
  assert.deepEqual(await p, { content: 'x' });
  assert.equal(fs.pendingCount(), 0);
});

test('a driver error rejects with its code', async () => {
  const { fs, reply } = setup();
  const p = fs.request('write_file', { path: 'a', content: 'b' });
  reply('ui-1', { ok: false, error: { code: 'changed_on_disk', message: 'changed' } });
  await assert.rejects(p, (err) => err.code === 'changed_on_disk' && err.message === 'changed');
});

test('command output streams to onOutput in order', async () => {
  const { fs, reply } = setup();
  const chunks = [];
  const p = fs.request('run_command', { command: 'ls' }, { onOutput: (t) => chunks.push(t) });
  assert.equal(fs.handle({ type: 'tool.output', payload: { call_id: 'ui-1', text: 'a\n' } }), true);
  fs.handle({ type: 'tool.output', payload: { call_id: 'ui-1', text: 'b\n' } });
  reply('ui-1', { ok: true, data: { exit_code: 0 } });
  await p;
  assert.deepEqual(chunks, ['a\n', 'b\n']);
});

test('file operations time out; commands never do', async () => {
  const { fs, timers } = setup();
  const file = fs.request('list_dir', { path: '.' });
  const cmd = fs.request('run_command', { command: 'sleep' });
  let cmdSettled = false;
  cmd.then(() => { cmdSettled = true; }, () => { cmdSettled = true; });
  timers.advance(FILE_OP_TIMEOUT_MS);
  await assert.rejects(file, (err) => err.code === 'timeout');
  await new Promise((r) => setImmediate(r));
  assert.equal(cmdSettled, false);
  assert.equal(FILE_OP_TIMEOUT_MS, 30000);
});

test('failAll rejects everything pending with the given code', async () => {
  const { fs } = setup();
  const a = fs.request('read_file', { path: 'a' });
  const b = fs.request('run_command', { command: 'x' });
  fs.failAll('driver_disconnected');
  await assert.rejects(a, (err) => err.code === 'driver_disconnected');
  await assert.rejects(b, (err) => err.code === 'driver_disconnected');
  assert.equal(fs.pendingCount(), 0);
});

test('events for other ids or types are not consumed', () => {
  const { fs } = setup();
  fs.request('read_file', { path: 'a' });
  assert.equal(fs.handle({ type: 'tool.result', payload: { call_id: 'call_agent', ok: true } }), false);
  assert.equal(fs.handle({ type: 'tool.output', payload: { call_id: 'ui-9', text: 'x' } }), false);
  assert.equal(fs.handle({ type: 'agent.delta', payload: { text: 'hi' } }), false);
});

test('cancel sends tool.cancel for that call', () => {
  const { fs, sent } = setup();
  fs.cancel('ui-7');
  assert.deepEqual(sent, [{ type: 'tool.cancel', payload: { call_id: 'ui-7' } }]);
});
