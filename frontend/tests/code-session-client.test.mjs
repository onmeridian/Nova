import { test } from 'node:test';
import assert from 'node:assert/strict';

// Reconnecting Nova Code session client: hello with last_seq, de-duplication by
// seq, ping/pong health, backoff, and no retry after the server refuses (1008).

globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const { createSessionClient } = await import('../src/features/code/state/sessionClient.js');

class FakeSocket {
  static instances = [];
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    this.closedWith = null;
    FakeSocket.instances.push(this);
  }
  send(text) { this.sent.push(JSON.parse(text)); }
  close(code = 1000) { this.closedWith = code; this.readyState = 3; }
  // server-side helpers
  open() { this.readyState = 1; this.onopen?.({}); }
  message(obj) { this.onmessage?.({ data: JSON.stringify({ v: 1, session_id: 'cs_1', payload: {}, ...obj }) }); }
  serverClose(code) { this.readyState = 3; this.onclose?.({ code }); }
}

function fakeTimers() {
  let next = 1;
  const t = { timeouts: new Map(), intervals: new Map() };
  t.setTimeout = (fn, ms) => { const id = next++; t.timeouts.set(id, { fn, ms }); return id; };
  t.clearTimeout = (id) => t.timeouts.delete(id);
  t.setInterval = (fn, ms) => { const id = next++; t.intervals.set(id, { fn, ms }); return id; };
  t.clearInterval = (id) => t.intervals.delete(id);
  t.runTimeouts = () => { const all = [...t.timeouts.values()]; t.timeouts.clear(); all.forEach((x) => x.fn()); return all.map((x) => x.ms); };
  t.tick = () => [...t.intervals.values()].forEach((x) => x.fn());
  return t;
}

function setup(extra = {}) {
  FakeSocket.instances = [];
  const timers = fakeTimers();
  const events = [];
  const statuses = [];
  const client = createSessionClient({
    sessionId: 'cs_1',
    WebSocketImpl: FakeSocket,
    urlFor: (id, role) => `ws://x/api/code/ws/${id}?role=${role}`,
    timers,
    onEvent: (env) => events.push(env),
    onStatus: (s) => statuses.push(s),
    ...extra,
  });
  client.connect();
  return { client, timers, events, statuses, sock: () => FakeSocket.instances.at(-1) };
}

test('hello carries last_seq after a reconnect', () => {
  const { timers, sock } = setup();
  sock().open();
  assert.deepEqual(sock().sent[0].type, 'hello');
  assert.equal(sock().sent[0].payload.last_seq, 0);
  sock().message({ type: 'user.message', seq: 1 });
  sock().message({ type: 'agent.delta', seq: 3 });
  sock().serverClose(1006);
  timers.runTimeouts();
  sock().open();
  assert.equal(FakeSocket.instances.length, 2);
  assert.equal(sock().sent[0].payload.last_seq, 3);
});

test('duplicate or older seq is ignored, unsequenced frames pass through', () => {
  const { client, events, sock } = setup();
  sock().open();
  sock().message({ type: 'welcome', seq: null });
  sock().message({ type: 'agent.delta', seq: 1 });
  sock().message({ type: 'agent.delta', seq: 1 });
  sock().message({ type: 'agent.delta', seq: 2 });
  sock().message({ type: 'agent.delta', seq: 1 });
  assert.deepEqual(events.map((e) => [e.type, e.seq]), [['welcome', null], ['agent.delta', 1], ['agent.delta', 2]]);
  assert.equal(client.lastSeq, 2);
});

test('invalid frames are dropped, not delivered', () => {
  const { events, sock } = setup();
  sock().open();
  sock().onmessage({ data: '{' });
  sock().message({ type: 'nope', seq: 5 });
  assert.equal(events.length, 0);
});

test('three unanswered pings make the next tick reconnect', () => {
  const { timers, statuses, sock } = setup();
  sock().open();
  timers.tick(); timers.tick(); timers.tick();
  assert.equal(sock().sent.filter((e) => e.type === 'ping').length, 3);
  assert.equal(FakeSocket.instances.length, 1);
  timers.tick();
  assert.equal(FakeSocket.instances[0].closedWith !== null, true);
  assert.equal(statuses.at(-1), 'reconnecting');
  timers.runTimeouts();
  assert.equal(FakeSocket.instances.length, 2);
});

test('a pong resets the missed-ping count', () => {
  const { timers, sock } = setup();
  sock().open();
  timers.tick(); timers.tick(); timers.tick();
  sock().message({ type: 'pong', seq: null });
  timers.tick();
  assert.equal(FakeSocket.instances.length, 1);
  assert.equal(FakeSocket.instances[0].closedWith, null);
});

test('ping interval is 20 seconds', () => {
  const { timers, sock } = setup();
  sock().open();
  assert.deepEqual([...timers.intervals.values()].map((x) => x.ms), [20000]);
});

test('backoff runs 500, 1000, 2000, 5000 then stays at 5000', () => {
  const { timers, sock } = setup();
  sock().open(); // once connected, the attempt cap no longer applies
  const delays = [];
  for (let i = 0; i < 6; i++) {
    sock().serverClose(1006);
    delays.push(...timers.runTimeouts());
  }
  assert.deepEqual(delays, [500, 1000, 2000, 5000, 5000, 5000]);
});

test('backoff resets after a successful open', () => {
  const { timers, sock } = setup();
  sock().serverClose(1006);
  timers.runTimeouts();
  sock().serverClose(1006);
  timers.runTimeouts();
  sock().open();
  sock().serverClose(1006);
  assert.deepEqual(timers.runTimeouts(), [500]);
});

test('close() stops reconnecting', () => {
  const { client, timers, statuses, sock } = setup();
  sock().open();
  client.close();
  sock().serverClose(1000);
  timers.runTimeouts();
  assert.equal(FakeSocket.instances.length, 1);
  assert.equal(statuses.at(-1), 'closed');
  assert.equal(timers.intervals.size, 0);
});

test('server refusal 1008 does not reconnect', () => {
  const { timers, statuses, sock } = setup();
  sock().serverClose(1008);
  assert.equal(timers.timeouts.size, 0);
  assert.equal(statuses.at(-1), 'closed');
});

test('send before open is queued and flushed after the welcome', () => {
  const { client, sock } = setup();
  client.send('user.message', { text: 'hi' });
  assert.equal(sock().sent.length, 0);
  sock().open();
  assert.deepEqual(sock().sent.map((e) => e.type), ['hello']);
  sock().message({ type: 'welcome', seq: null, payload: { epoch: 'e1' } });
  assert.deepEqual(sock().sent.map((e) => e.type), ['hello', 'user.message']);
  assert.equal(sock().sent[1].payload.text, 'hi');
  assert.equal(sock().sent[1].session_id, 'cs_1');
});

test('status goes connecting then open', () => {
  const { statuses, sock } = setup();
  sock().open();
  assert.deepEqual(statuses, ['connecting', 'open']);
});

test('gives up after 5 failed attempts if it never connected', () => {
  const { timers, statuses, sock } = setup();
  for (let i = 0; i < 5; i++) {
    sock().serverClose(1006);
    timers.runTimeouts();
  }
  assert.equal(FakeSocket.instances.length, 5);
  assert.equal(timers.timeouts.size, 0);
  assert.equal(statuses.at(-1), 'closed');
});

test('a session that once connected keeps retrying past 5 drops', () => {
  const { timers, sock } = setup();
  sock().open();
  for (let i = 0; i < 7; i++) {
    sock().serverClose(1006);
    timers.runTimeouts();
  }
  assert.equal(FakeSocket.instances.length, 8);
});

test('1013 (fell behind) reconnects and replays from lastSeq', () => {
  const { timers, sock } = setup();
  sock().open();
  sock().message({ type: 'agent.delta', seq: 7 });
  sock().serverClose(1013);
  assert.deepEqual(timers.runTimeouts(), [500]);
  sock().open();
  assert.equal(sock().sent[0].payload.last_seq, 7);
});



test('hello carries the epoch once the server has given one', () => {
  const { timers, sock } = setup();
  sock().open();
  assert.deepEqual(sock().sent[0].payload, { last_seq: 0 });
  sock().message({ type: 'welcome', payload: { epoch: 'e1' } });
  sock().message({ type: 'user.message', seq: 4 });
  sock().serverClose(1006);
  timers.runTimeouts();
  sock().open();
  assert.deepEqual(sock().sent[0].payload, { last_seq: 4, epoch: 'e1' });
});

test('epoch change resets the timeline', () => {
  let resets = 0;
  const { timers, sock, events } = setup({ onReset: () => { resets += 1; } });
  sock().open();
  sock().message({ type: 'welcome', payload: { epoch: 'e1' } });
  sock().message({ type: 'user.message', seq: 9 });
  sock().serverClose(1006);
  timers.runTimeouts();
  sock().open();
  sock().message({ type: 'welcome', payload: { epoch: 'e2' } });
  assert.equal(resets, 1);
  sock().message({ type: 'user.message', seq: 1, id: 'again' }); // the rebuilt replay starts at 1
  assert.equal(events.at(-1).id, 'again');
  sock().message({ type: 'welcome', payload: { epoch: 'e2' } });
  assert.equal(resets, 1); // same epoch: nothing to reset
});

test('live sessions unavailable: status says so and retries never give up until a welcome', () => {
  const { timers, statuses, sock } = setup();
  for (let i = 0; i < 8; i += 1) {
    sock().open();
    sock().message({ type: 'error', payload: { code: 'live_unavailable', message: 'Live sessions are unavailable right now.' } });
    sock().serverClose(1013);
    assert.equal(statuses.at(-1), 'unavailable');
    timers.runTimeouts();
  }
  assert.ok(!statuses.includes('closed'));
  const afterFirstRefusal = statuses.slice(statuses.indexOf('unavailable'));
  assert.equal(afterFirstRefusal.filter((s) => s === 'open').length, 0); // retries that are refused never show as connected
  sock().open();
  sock().message({ type: 'welcome', seq: null, payload: { epoch: 'e1' } });
  assert.equal(statuses.at(-1), 'open');
});

test('frames sent before the welcome wait for it, so a refused socket loses nothing', () => {
  const { client, timers, sock } = setup();
  sock().open();
  client.send('tool.request', { call_id: 'p1', op: 'list_dir', args: { path: '' } });
  sock().message({ type: 'error', payload: { code: 'live_unavailable', message: 'down' } });
  sock().serverClose(1013);
  assert.deepEqual(FakeSocket.instances[0].sent.map((e) => e.type), ['hello']);
  timers.runTimeouts();
  sock().open();
  sock().message({ type: 'welcome', seq: null, payload: { epoch: 'e1' } });
  assert.deepEqual(sock().sent.map((e) => e.type), ['hello', 'tool.request']);
  client.send('user.message', { text: 'now' }); // after the welcome: straight out
  assert.equal(sock().sent.at(-1).type, 'user.message');
});

test('#170 the address arrives later: one socket, none after closing, and a failure is tried again', async () => {
  const waiting = [];
  const tick = () => new Promise((resolve) => setImmediate(resolve));
  const { client, timers, statuses } = setup({
    urlFor: () => new Promise((resolve, reject) => { waiting.push({ resolve, reject }); }),
  });
  client.connect(); // a second call while the first is still waiting
  assert.equal(waiting.length, 1);
  waiting[0].reject(new Error('ws_ticket_failed'));
  await tick();
  assert.equal(statuses.at(-1), 'reconnecting');
  timers.runTimeouts();
  client.close();
  waiting[1].resolve('ws://x/old');
  await tick();
  assert.equal(FakeSocket.instances.length, 0);
  client.connect();
  waiting[2].resolve('ws://x/new');
  await tick();
  assert.equal(FakeSocket.instances.length, 1);
});
