import { test } from 'node:test';
import assert from 'node:assert/strict';

// Browsers cannot set WebSocket headers, and addresses end up in logs, so the live-trace
// socket (/api/ws/trace/{id}) is opened with a one-use ticket and never the access token.

const store = new Map();
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
};
let asked = [];
globalThis.fetch = async (url, options) => {
  asked.push([String(url), options]);
  return { ok: true, status: 200, json: async () => ({ ticket: 'one/use+ticket=' }) };
};
const { getTraceWebSocketUrl } = await import('../src/services/http.js');
const { STORAGE_KEYS } = await import('../src/config/env.js');

test('#170 trace socket URL carries a ticket, not the access token', async () => {
  localStorage.setItem(STORAGE_KEYS.accessToken, 'abc.def/ghi+=');
  const url = new URL(await getTraceWebSocketUrl('trace_123'));
  assert.match(url.protocol, /^wss?:$/);
  assert.equal(url.pathname.endsWith('/api/ws/trace/trace_123'), true);
  assert.equal(url.searchParams.get('ticket'), 'one/use+ticket=');
  assert.equal(url.search.includes('abc.def'), false);
  assert.match(asked[0][0], /\/api\/auth\/ws-ticket$/);
  assert.equal(asked[0][1].headers.Authorization, 'Bearer abc.def/ghi+=');
});

test('#170 no ticket, no address', async () => {
  const working = globalThis.fetch;
  globalThis.fetch = async () => ({ ok: false, status: 503, json: async () => ({}) });
  await assert.rejects(getTraceWebSocketUrl('trace_123'), /ws_ticket_failed/);
  globalThis.fetch = working;
});

test('no token stored means no ticket parameter', async () => {
  store.clear();
  const url = new URL(await getTraceWebSocketUrl('trace_123'));
  assert.equal(url.searchParams.has('ticket'), false);
});

test('empty trace id still returns empty string', async () => {
  assert.equal(await getTraceWebSocketUrl(''), '');
});

test('a relative /api base does not double the /api segment', async () => {
  const { execFileSync } = await import('node:child_process');
  const script = `
    globalThis.localStorage = { getItem: () => 'tok', setItem() {}, removeItem() {} };
    globalThis.window = { location: { protocol: 'https:', host: 'nova.example' } };
    globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => ({ ticket: 'tkt' }) });
    const { getTraceWebSocketUrl } = await import('./src/services/http.js');
    process.stdout.write(await getTraceWebSocketUrl('t1'));
  `;
  const out = execFileSync(process.execPath, ['--input-type=module', '-e', script], {
    cwd: new URL('..', import.meta.url),
    env: { ...process.env, VITE_BACKEND_URL: '/api' },
  }).toString();
  assert.equal(out, 'wss://nova.example/api/ws/trace/t1?ticket=tkt');
});
