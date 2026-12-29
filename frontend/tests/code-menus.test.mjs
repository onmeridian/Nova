import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { foldersOf, timeAgo } from '../src/features/code/agent/sessions.js';

const read = (p) => fs.readFileSync(new URL(`../src/features/code/${p}`, import.meta.url), 'utf8');

test('a folder is offered once, however many sessions use it', () => {
  const folders = foldersOf([{ session_id: '1', workspace: 'repo' }, { session_id: '2', workspace: 'repo' }, { session_id: '3', workspace: 'web' }]);
  assert.deepEqual(folders.map((f) => [f.session_id, f.workspace, f.count]), [['1', 'repo', 2], ['3', 'web', 1]]);
});

test('sessions say how long ago they were used', () => {
  const now = new Date('2026-12-25T12:00:00Z');
  for (const [at, text] of [['2026-12-25T11:59:40Z', 'just now'], ['2026-12-25T11:55:00Z', '5 min ago'], ['2026-12-25T09:00:00Z', '3 h ago'], ['2026-12-22T12:00:00Z', '3 d ago'], [undefined, '']]) {
    assert.equal(timeAgo(at, now), text);
  }
});

test('pickers are styled menus, and the model is chosen before the first message', () => {
  for (const file of ['AgentPanel.jsx', 'agent/NewAgent.jsx']) assert.doesNotMatch(read(file), /<select/);
  assert.match(read('CodeApp.jsx'), /models\.length > 0 \? <ModelMenu/);
  const menu = read('agent/Menu.jsx');
  for (const part of ['aria-haspopup="listbox"', 'role="option"', "'ArrowDown'", "'Escape'"]) assert.ok(menu.includes(part), part);
});

test('replies are rendered as markdown', () => {
  assert.match(read('AgentPanel.jsx'), /<MarkdownMessage content=\{item\.text\}/);
});

test('a server time without a zone is read as UTC', async () => {
  const { serverDate } = await import('../src/features/code/agent/sessions.js');
  assert.equal(serverDate('2026-12-25T07:40:00.123000').toISOString(), '2026-12-25T07:40:00.123Z');
  assert.equal(serverDate('2026-12-25T07:40:00+00:00').toISOString(), '2026-12-25T07:40:00.000Z');
  assert.equal(serverDate('2026-12-25T07:40:00Z').toISOString(), '2026-12-25T07:40:00.000Z');
  assert.equal(timeAgo('2026-12-25T11:55:00', new Date('2026-12-25T12:00:00Z')), '5 min ago');
});
