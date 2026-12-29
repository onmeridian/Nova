import { test } from 'node:test';
import assert from 'node:assert/strict';

// Nova Code session protocol: must match nova/code/protocol.py in the backend.

const store = new Map();
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
};
const { PROTOCOL_VERSION, MESSAGE_TYPES, makeEnvelope, parseEnvelope } =
  await import('../src/features/code/protocol/envelope.js');
globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => ({ ticket: 'one/use+ticket=' }) });
const { getCodeWebSocketUrl } = await import('../src/services/http.js');
const { STORAGE_KEYS } = await import('../src/config/env.js');

const TYPES = [
  'hello', 'welcome', 'user.message', 'agent.delta', 'agent.step', 'agent.todo', 'session.compacted', 'tool.request',
  'tool.output', 'tool.result', 'approval.request', 'approval.decision', 'run.cancel',
  'run.done', 'fs.event', 'session.state', 'ping', 'pong', 'error', 'tool.cancel', 'driver.attach',
  'turn.stored', 'code.rewind.plan', 'code.rewind.plan.result', 'code.rewind', 'code.rewound', 'code.commit.suggest', 'code.commit.suggestion', 'usage',
];

test('message types match the backend protocol exactly', () => {
  assert.equal(PROTOCOL_VERSION, 1);
  assert.deepEqual([...MESSAGE_TYPES].sort(), [...TYPES].sort());
  assert.equal(Object.isFrozen(MESSAGE_TYPES), true);
});

test('makeEnvelope fills version, id and timestamp', () => {
  const env = makeEnvelope('ping', {}, { sessionId: 'cs_1' });
  assert.equal(env.v, 1);
  assert.equal(env.type, 'ping');
  assert.equal(env.session_id, 'cs_1');
  assert.equal(env.turn_id, null);
  assert.equal(env.seq, null);
  assert.equal(typeof env.id, 'string');
  assert.ok(env.id.length >= 8);
  assert.ok(!Number.isNaN(Date.parse(env.ts)));
  assert.deepEqual(env.payload, {});
});

test('makeEnvelope rejects unknown types', () => {
  assert.throws(() => makeEnvelope('nope', {}, { sessionId: 'cs_1' }), /unknown message type/);
});

test('parseEnvelope accepts a valid frame', () => {
  const env = makeEnvelope('welcome', { protocol: 1 }, { sessionId: 'cs_1' });
  const result = parseEnvelope(JSON.stringify({ ...env, seq: 4 }));
  assert.equal(result.ok, true);
  assert.equal(result.env.seq, 4);
  assert.equal(result.env.type, 'welcome');
});

test('parseEnvelope reports the same error codes as the backend', () => {
  assert.deepEqual(parseEnvelope('{'), { ok: false, code: 'bad_json' });
  assert.deepEqual(parseEnvelope('{"v":1,"type":"nope","session_id":"a"}'), { ok: false, code: 'bad_envelope' });
  assert.deepEqual(parseEnvelope('[1]'), { ok: false, code: 'bad_envelope' });
  assert.deepEqual(parseEnvelope('{"v":1,"type":"ping"}'), { ok: false, code: 'bad_envelope' });
  assert.deepEqual(parseEnvelope('{"v":2,"type":"ping","session_id":"a"}'), { ok: false, code: 'unsupported_version' });
});

test('session socket URL carries a ticket and the role', async () => {
  localStorage.setItem(STORAGE_KEYS.accessToken, 'abc.def/ghi+=');
  const url = new URL(await getCodeWebSocketUrl('cs_1', 'ui'));
  assert.match(url.protocol, /^wss?:$/);
  assert.equal(url.pathname.endsWith('/api/code/ws/cs_1'), true);
  assert.equal(url.searchParams.get('ticket'), 'one/use+ticket=');
  assert.equal(url.searchParams.get('role'), 'ui');
});

test('session socket URL: empty id gives empty string, bad role throws', async () => {
  assert.equal(await getCodeWebSocketUrl('', 'ui'), '');
  await assert.rejects(getCodeWebSocketUrl('cs_1', 'admin'), /role/);
});

test('session socket URL with a relative /api base', async () => {
  const { execFileSync } = await import('node:child_process');
  const script = `
    globalThis.localStorage = { getItem: () => 'tok', setItem() {}, removeItem() {} };
    globalThis.window = { location: { protocol: 'https:', host: 'nova.example' } };
    globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => ({ ticket: 'tkt' }) });
    const { getCodeWebSocketUrl } = await import('./src/services/http.js');
    process.stdout.write(await getCodeWebSocketUrl('cs_1', 'ui'));
  `;
  const out = execFileSync(process.execPath, ['--input-type=module', '-e', script], {
    cwd: new URL('..', import.meta.url),
    env: { ...process.env, VITE_BACKEND_URL: '/api' },
  }).toString();
  assert.equal(out, 'wss://nova.example/api/code/ws/cs_1?ticket=tkt&role=ui');
});
