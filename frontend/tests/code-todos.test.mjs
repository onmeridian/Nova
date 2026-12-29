import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { initialTimeline, reduceTimeline } from '../src/features/code/state/timeline.js';

const read = (p) => fs.readFileSync(p, 'utf8');
const run = (events) => events.reduce((s, [type, payload], i) => reduceTimeline(s, { type, payload, seq: i + 1, id: `e${i}` }), initialTimeline);
const todos = (s) => s.items.filter((i) => i.kind === 'todo').map((i) => i.items.map((t) => t.status));

test('each turn keeps only its latest to-do list', () => {
  const s = run([
    ['user.message', { text: 'one' }],
    ['agent.todo', { items: [{ text: 'a', status: 'in_progress' }] }],
    ['agent.delta', { text: 'working' }],
    ['agent.todo', { items: [{ text: 'a', status: 'done' }] }],
    ['user.message', { text: 'two' }],
    ['agent.todo', { items: [{ text: 'b', status: 'pending' }] }],
  ]);
  assert.deepEqual(todos(s), [['done'], ['pending']]);
});

test('an edit applied without asking keeps its diff', () => {
  const s = run([
    ['agent.step', { call_id: 'c', tool: 'edit_file', args: { path: 'a' }, status: 'running', auto: true, diff: '+x', new_file: false }],
    ['agent.step', { call_id: 'c', tool: 'edit_file', status: 'done' }],
  ]);
  assert.equal(s.items[0].diff, '+x');
  assert.equal(s.items[0].auto, true);
});

test('the panel has the switch, sends it, and shows the list and diff', () => {
  const panel = read('src/features/code/AgentPanel.jsx');
  assert.match(read('src/features/code/agent/pickers.jsx'), /value: 'edits', label: 'Accept edits'/);
  assert.match(panel, /onSend\(value, mode, permission === 'edits' \|\| permission === 'auto', extra\)/);
  assert.match(panel, /<TodoList/);
  assert.match(panel, /item\.auto/);
  assert.match(read('src/features/code/CodeApp.jsx'), /auto_accept: autoAccept/);
});

test('a summary marks the conversation and /compact asks for one', () => {
  const s = run([['user.message', { text: '/compact' }], ['session.compacted', { summary: 'did things' }]]);
  assert.deepEqual([s.items[1].kind, s.items[1].summary], ['compacted', 'did things']);
  assert.match(read('src/features/code/AgentPanel.jsx'), /Earlier messages summarized/);
  assert.match(read('src/features/code/CodeApp.jsx'), /text: '\/compact', compact: true/);
});

test('the new events pass the page gate, like every type the server sends', async () => {
  const { MESSAGE_TYPES, parseEnvelope } = await import('../src/features/code/protocol/envelope.js');
  for (const type of ['agent.todo', 'session.compacted']) {
    assert.equal(parseEnvelope(JSON.stringify({ v: 1, type, session_id: 's', payload: {} })).ok, true, type);
  }
  const schema = '../nova-code-backend/docs/nova-code/protocol.schema.json';
  if (fs.existsSync(schema)) { // only where the backend sits next door
    assert.deepEqual([...MESSAGE_TYPES].sort(), [...JSON.parse(read(schema)).$defs.MessageType.enum].sort());
  }
});
