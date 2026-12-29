import { test } from 'node:test';
import assert from 'node:assert/strict';

// Turn limits, the usage line, and the model a session uses.
const { initialTimeline, reduceTimeline, turnUsageText } = await import('../src/features/code/state/timeline.js');
const { formatUsage, compactTokens } = await import('../src/features/code/state/usage.js');
const { MESSAGE_TYPES, parseEnvelope } = await import('../src/features/code/protocol/envelope.js');

let seq = 0;
const ev = (type, payload = {}, extra = {}) => ({ type, seq: ++seq, id: `e${seq}`, payload, ...extra });
const run = (...events) => events.reduce(reduceTimeline, initialTimeline);
const notices = (s) => s.items.filter((i) => i.kind === 'notice').map((i) => i.text);

test('formatUsage gives the exact usage line', () => {
  assert.equal(formatUsage({ turn_tokens: 3420, today_tokens: 41000, daily_limit: 5000000 }), '3,420 tokens · today 41k of 5M');
  assert.equal(compactTokens(999), '999');
  assert.equal(compactTokens(1500000), '1.5M');
  assert.equal(compactTokens(41000), '41k');
  assert.equal(compactTokens(41250), '41.3k');
  assert.equal(compactTokens(0), '0');
  assert.equal(formatUsage({ turn_tokens: 1, today_tokens: 999, daily_limit: 1000 }), '1 token · today 999 of 1k');
});

test('each new stop reason has its own message, and the server message wins', () => {
  for (const reason of ['max_model_calls', 'max_tool_calls', 'turn_tokens', 'session_tokens', 'daily_tokens', 'repeated_failure']) {
    const s = run(ev('user.message', { text: 'go' }), ev('run.done', { reason }));
    assert.equal(notices(s).length, 1, reason);
    assert.ok(notices(s)[0].length > 10, reason);
  }
  const exact = 'Stopped: this turn reached its limit of 12 model calls.';
  assert.deepEqual(notices(run(ev('run.done', { reason: 'max_model_calls', message: exact }))), [exact]);
  const failing = 'This keeps failing, so I stopped. Tell me how to proceed.';
  assert.deepEqual(notices(run(ev('run.done', { reason: 'repeated_failure' }))), [failing]);
  // old stored turns keep their wording
  assert.match(notices(run(ev('run.done', { reason: 'max_steps' })))[0], /^Stopped after/);
  // a completed or cancelled turn shows no limit message from message text
  assert.deepEqual(notices(run(ev('run.done', { reason: 'completed', message: '' }))), []);
});

test('usage attaches to the right turn; replayed turns show their own tokens', () => {
  const s = run(
    ev('user.message', { text: 'one' }, { id: 't1' }), ev('turn.stored', { turn_id: 't1', index: 0, tokens: 1200 }),
    ev('user.message', { text: 'two' }, { id: 't2' }), ev('turn.stored', { turn_id: 't2', index: 1, tokens: 3420 }),
    ev('usage', { turn_id: 't2', turn_tokens: 3420, session_tokens: 4620, today_tokens: 41000, daily_limit: 5000000 }),
  );
  const [one, two] = s.items.filter((i) => i.kind === 'user');
  assert.equal(turnUsageText(one), '1,200 tokens');
  assert.equal(turnUsageText(two), '3,420 tokens · today 41k of 5M');
  assert.equal(turnUsageText({ kind: 'user' }), '');
});

test('the envelope accepts usage', () => {
  assert.ok(MESSAGE_TYPES.includes('usage'));
  const { ok, env } = parseEnvelope(JSON.stringify({ v: 1, type: 'usage', session_id: 's', seq: 3, id: 'x', ts: new Date().toISOString(), payload: { turn_id: 't' } }));
  assert.equal(ok, true);
  assert.equal(env.type, 'usage');
});

test('the same error repeated (each reconnect while Redis is down) shows once', () => {
  const down = { code: 'live_unavailable', message: 'Live sessions are unavailable right now.' };
  const s = run(ev('error', down), ev('error', down), ev('error', down));
  assert.deepEqual(notices(s), ['Live sessions are unavailable right now.']);
});
