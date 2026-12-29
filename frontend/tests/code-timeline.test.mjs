import { test } from 'node:test';
import assert from 'node:assert/strict';

// The agent panel's state: session events in, chat items out.
const { initialTimeline, reduceTimeline } = await import('../src/features/code/state/timeline.js');

let seq = 0;
const ev = (type, payload = {}, extra = {}) => ({ type, seq: ++seq, id: `e${seq}`, payload, ...extra });
const run = (...events) => events.reduce(reduceTimeline, initialTimeline);

test('a turn becomes user and agent messages and ends idle', () => {
  const s1 = run(ev('user.message', { text: 'fix it' }), ev('session.state', { running: true }));
  assert.equal(s1.running, true);
  const s2 = [ev('agent.delta', { text: 'On it.' }), ev('run.done', { reason: 'completed' })].reduce(reduceTimeline, s1);
  assert.deepEqual(s2.items.map((i) => [i.kind, i.text]), [['user', 'fix it'], ['agent', 'On it.']]);
  assert.equal(s2.running, false);
});

test('tool steps become one card that tracks status and output', () => {
  const s = run(
    ev('agent.step', { call_id: 'c1', tool: 'run_command', args: { command: 'pytest' }, status: 'running' }),
    ev('tool.output', { call_id: 'c1', text: 'collected 3\n' }),
    ev('tool.output', { call_id: 'c1', text: '3 passed\n' }),
    ev('agent.step', { call_id: 'c1', tool: 'run_command', status: 'done' }),
    ev('agent.step', { call_id: 'c2', tool: 'read_file', args: { path: 'x' }, status: 'running' }),
    ev('agent.step', { call_id: 'c2', tool: 'read_file', status: 'failed', error: { code: 'not_found', message: 'missing' } }),
  );
  assert.equal(s.items.length, 2);
  assert.deepEqual([s.items[0].status, s.items[0].output], ['done', 'collected 3\n3 passed\n']);
  assert.deepEqual(s.items[0].args, { command: 'pytest' });
  assert.equal(s.items[1].status, 'failed');
  assert.equal(s.items[1].error.message, 'missing');
});

test('approvals are pending until decided, and expire when the run ends', () => {
  const s1 = run(
    ev('approval.request', { approval_id: 'a1', kind: 'edit', path: 'a.py', diff: '-x\n+y\n' }),
    ev('approval.request', { approval_id: 'a2', kind: 'command', command: 'rm -rf build' }),
    ev('approval.decision', { approval_id: 'a1', approved: true }),
  );
  assert.deepEqual(s1.items.map((i) => i.decision), ['accepted', null]);
  assert.equal(s1.items[0].diff, '-x\n+y\n');
  assert.equal(s1.items[1].command, 'rm -rf build');
  const s2 = reduceTimeline(s1, ev('run.done', { reason: 'cancelled' }));
  assert.deepEqual(s2.items.slice(0, 2).map((i) => i.decision), ['accepted', 'expired']);
});

test('run endings other than completed leave a notice', () => {
  const s = run(ev('run.done', { reason: 'error', message: 'needs azure_openai' }), ev('run.done', { reason: 'max_steps' }));
  const notices = s.items.filter((i) => i.kind === 'notice');
  assert.equal(notices.length, 2);
  assert.match(notices[0].text, /azure_openai/);
  assert.match(notices[1].text, /25 steps/);
});

test('session.state sets the driver flag and errors become notices', () => {
  assert.equal(initialTimeline.driver, null);
  const s = run(ev('session.state', { driver_connected: true }), ev('error', { code: 'run_in_progress', message: 'busy' }, { seq: null }));
  assert.equal(s.driver, true);
  assert.equal(s.items.at(-1).text, 'busy');
});

test('replayed duplicates are ignored', () => {
  const once = ev('user.message', { text: 'hi' });
  const s = run(once, once);
  assert.equal(s.items.length, 1);
});

test('running comes from the server, not from a sent message', () => {
  // A refused message (bad_message, run_in_progress) never starts a run, so it must not show Stop.
  assert.equal(run(ev('user.message', { text: '' })).running, false);
  const s = run(ev('session.state', { running: true }));
  assert.equal(s.running, true);
  assert.equal(reduceTimeline(s, ev('session.state', { running: false })).running, false);
  assert.equal(reduceTimeline(s, ev('session.state', { driver_connected: true })).running, true);
});

test('welcome carries the state a reloaded page missed', () => {
  const s = run({ type: 'welcome', payload: { state: { driver_connected: true, running: true } } });
  assert.equal(s.driver, true);
  assert.equal(s.running, true);
  assert.equal(run({ type: 'welcome', payload: {} }).running, false);
});

test('cards still spinning when a run ends are marked stopped', () => {
  const s = run(ev('agent.step', { call_id: 'c1', tool: 'run_command', status: 'running' }),
    ev('run.done', { reason: 'cancelled' }));
  assert.equal(s.items.find((i) => i.kind === 'tool').status, 'stopped');
});

test('running and finished agent commands are listed with their output for the terminal', async () => {
  const { agentCommands } = await import('../src/features/code/state/timeline.js');
  const s = run(
    ev('agent.step', { call_id: 'c1', tool: 'run_command', args: { command: 'pytest' }, status: 'running' }),
    ev('tool.output', { call_id: 'c1', text: '3 passed\n' }),
    ev('agent.step', { call_id: 'c1', tool: 'run_command', args: { command: 'pytest' }, status: 'done' }),
    ev('agent.step', { call_id: 'c2', tool: 'read_file', args: { path: 'a' }, status: 'done' }),
    ev('agent.step', { call_id: 'c3', tool: 'run_command', args: { command: 'sleep 9' }, status: 'running' }),
  );
  assert.deepEqual(agentCommands(s).map((c) => [c.callId, c.status]), [['c1', 'done'], ['c3', 'running']]);
  assert.equal(agentCommands(s)[0].output, '3 passed\n');
});

test('edit approvals keep the before and after texts for the review tab', () => {
  const s = run(ev('approval.request', { approval_id: 'ap1', kind: 'edit', path: 'a.py', diff: '-a\n+b', new_file: false, before: 'a', after: 'b' }));
  const item = s.items.find((i) => i.kind === 'approval');
  assert.deepEqual([item.before, item.after], ['a', 'b']);
  const big = run(ev('approval.request', { approval_id: 'ap2', kind: 'edit', path: 'b.py', diff: 'd' })).items.find((i) => i.kind === 'approval');
  assert.deepEqual([big.before, big.after], [null, null]);
});

test('a failed agent command carries its exit code to the terminal', async () => {
  const { agentCommands } = await import('../src/features/code/state/timeline.js');
  const s = run(
    ev('agent.step', { call_id: 'c1', tool: 'run_command', args: { command: 'pytest' }, status: 'running' }),
    ev('agent.step', { call_id: 'c1', tool: 'run_command', args: { command: 'pytest' }, status: 'failed', exit_code: 1 }),
  );
  assert.equal(agentCommands(s)[0].exitCode, 1);
});


test('deltas with one message_id form one bubble', () => {
  const s = run(
    ev('agent.delta', { text: 'Hel', message_id: 'm1' }),
    ev('agent.delta', { text: 'lo', message_id: 'm1' }),
    ev('agent.step', { call_id: 'c1', tool: 'read_file', args: {}, status: 'running' }),
    ev('agent.delta', { text: 'Next', message_id: 'm2' }),
  );
  assert.deepEqual(s.items.map((i) => [i.kind, i.text ?? i.tool]), [['agent', 'Hello'], ['tool', 'read_file'], ['agent', 'Next']]);
});

test('turn.stored marks the user message', () => {
  const s = run(ev('user.message', { text: 'go' }, { id: 't1' }), ev('turn.stored', { turn_id: 't1', index: 0, has_checkpoint: true, stop_reason: 'completed' }));
  assert.deepEqual([s.items[0].turnId, s.items[0].turnIndex, s.items[0].hasCheckpoint, s.items[0].interrupted], ['t1', 0, true, false]);
  const i = run(ev('user.message', { text: 'go' }, { id: 't2' }), ev('turn.stored', { turn_id: 't2', index: 3, has_checkpoint: true, stop_reason: 'interrupted' }));
  assert.equal(i.items[0].interrupted, true);
});

test('rewound removes the turn and later ones and fills the draft', () => {
  const s = run(
    ev('user.message', { text: 'one' }, { id: 't1' }), ev('agent.delta', { text: 'a', message_id: 'm1' }),
    ev('user.message', { text: 'two' }, { id: 't2' }), ev('agent.delta', { text: 'b', message_id: 'm2' }),
    ev('user.message', { text: 'three' }, { id: 't3' }),
    { type: 'code.rewound', payload: { turn_id: 't2', restored: ['a.py'], deleted: [], skipped: [], failed: [], user_text: 'two' } },
  );
  assert.deepEqual(s.items.map((i) => i.text), ['one', 'a']);
  assert.equal(s.draft.text, 'two');
  assert.equal(s.rewind.done.restored[0], 'a.py');
});

test('rewound with failures keeps the turns', () => {
  const s = run(
    ev('user.message', { text: 'one' }, { id: 't1' }),
    { type: 'code.rewound', payload: { turn_id: 't1', restored: [], deleted: [], skipped: [], failed: [{ path: 'a.py', message: 'locked' }] } },
  );
  assert.equal(s.items.length, 1);
  assert.equal(s.draft, null);
  assert.deepEqual(s.rewind.failed, [{ path: 'a.py', message: 'locked' }]);
  const refused = reduceTimeline(s, { type: 'code.rewound', payload: { turn_id: 't1', error: 'Stop the agent first' } });
  assert.equal(refused.rewind.error, 'Stop the agent first');
});

test('the rewind plan is kept for the dialog', () => {
  const plan = { turn_id: 't1', restore: ['a.py'], delete: [], changed_since: [], has_files: true };
  const s = reduceTimeline(initialTimeline, { type: 'code.rewind.plan.result', payload: plan });
  assert.deepEqual(s.rewind.plan, plan);
});

test('a reset clears the timeline but keeps the draft', () => {
  const s = run(ev('user.message', { text: 'one' }, { id: 't1' }), { type: 'code.rewound', payload: { turn_id: 't1', failed: [], user_text: 'one' } }, ev('user.message', { text: 'x' }));
  const r = reduceTimeline(s, { type: 'timeline.reset' });
  assert.deepEqual([r.items, r.lastSeq, r.draft.text], [[], 0, 'one']);
});

test('a session.state notice becomes an info line', () => {
  const s = run(ev('session.state', { notice: "Earlier turns aren't shown (3 hidden)" }));
  assert.deepEqual(s.items.map((i) => [i.kind, i.tone, i.text]), [['notice', 'info', "Earlier turns aren't shown (3 hidden)"]]);
});
