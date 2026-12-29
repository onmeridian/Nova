import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const read = (p) => fs.readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('a side question sends at most the last ten messages', async () => {
  const calls = [];
  globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  globalThis.fetch = async (url, opts) => { calls.push({ url, opts }); return { ok: true, status: 200, json: async () => ({ answer: 'yes' }) }; };
  const { askSide, attachSession } = await import('../src/features/code/codeApi.js');
  const history = Array.from({ length: 14 }, (_, i) => ({ role: i % 2 ? 'assistant' : 'user', text: `m${i}` }));
  assert.equal((await askSide('cs_1', 'why?', history)).answer, 'yes');
  assert.match(calls[0].url, /\/api\/code\/sessions\/cs_1\/side$/);
  const body = JSON.parse(calls[0].opts.body);
  assert.equal(body.history.length, 10);
  assert.equal(body.history[0].text, 'm4');
  await attachSession('cs_2', 'cs_1');
  assert.match(calls[1].url, /cs_2\/attach$/);
  assert.deepEqual(JSON.parse(calls[1].opts.body), { from_session: 'cs_1' });
});

test('the side chat keeps a failed question and never touches the main chat', () => {
  const panel = read('src/features/code/agent/SideChat.jsx');
  assert.match(panel, /setText\(question\)/, 'a failed question comes back to the box');
  assert.doesNotMatch(panel, /user\.message|dispatch\(/);
});

test('a new agent can use a folder that is already connected', () => {
  const app = read('src/features/code/CodeApp.jsx');
  assert.match(app, /attachSession\(created\.session_id/);
  assert.match(app, /driver_connected/);
  assert.match(app, /<SideChat sessionId=\{sessionId\}/);
});
