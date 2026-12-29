import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const read = (p) => fs.readFileSync(new URL(`../src/features/code/${p}`, import.meta.url), 'utf8');

test('the agent window sits beside the main sidebar and uses the width', () => {
  assert.doesNotMatch(read('CodeApp.jsx'), /fixed inset-0 z-40/);
  assert.doesNotMatch(read('agent/AgentLayout.jsx'), /max-w-3xl/);
});

test('chat entries are flat, not boxed cards', () => {
  const panel = read('AgentPanel.jsx');
  assert.doesNotMatch(panel, /<li className="rounded-lg border /);
  assert.doesNotMatch(read('TodoList.jsx'), /rounded-lg border /);
});

test('sessions can be searched from the sidebar', () => {
  const list = read('agent/SessionList.jsx');
  assert.match(list, /aria-label="Search sessions"/);
  assert.match(list, /rowTitle\(s\)\} \$\{s\.workspace\}`\.toLowerCase\(\)\.includes\(/);
});

test('the Nova Code sidebar collapses', () => {
  const list = read('agent/SessionList.jsx');
  assert.match(list, /aria-label="Collapse the sidebar"/);
  for (const name of ['Projects', 'Your library', 'Plugins']) assert.ok(list.includes(name), name);
});

test('auto mode and effort travel with the message', () => {
  const panel = read('AgentPanel.jsx');
  assert.match(panel, /permission === 'auto'\) extra\.auto_run = true/);
  assert.match(panel, /reasoning && effort\) extra\.effort = effort/);
});

test('projects group sessions by folder', async () => {
  const { groupByFolder } = await import('../src/features/code/agent/sessions.js');
  const groups = groupByFolder([{ workspace: 'a', session_id: '1' }, { workspace: 'b', session_id: '2' }, { workspace: 'a', session_id: '3' }]);
  assert.deepEqual(groups.map((g) => [g.label, g.sessions.length]), [['a', 2], ['b', 1]]);
});
