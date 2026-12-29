import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { readView, saveView } from '../src/features/code/agent/view.js';
import { groupByDay, keepOpened, MAX_OPEN, rowTitle } from '../src/features/code/agent/sessions.js';

const read = (p) => fs.readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const memory = () => { const data = {}; return { getItem: (k) => data[k] ?? null, setItem: (k, v) => { data[k] = v; } }; };

test('the agent window is the default view and the choice is remembered', () => {
  const store = memory();
  assert.equal(readView(store), 'agent');
  saveView('ide', store);
  assert.equal(readView(store), 'ide');
  assert.equal(readView({ getItem() { throw new Error('blocked'); } }), 'agent');
});

test('sessions are grouped by local day, newest first', () => {
  const now = new Date(2026, 11, 25, 0, 30);
  const at = (d, h) => ({ session_id: `${d}-${h}`, last_active: new Date(2026, 11, d, h).toISOString() });
  const groups = groupByDay([at(25, 0), at(24, 23), at(20, 9)], now);
  assert.deepEqual(groups.map((g) => g.label).slice(0, 2), ['Today', 'Yesterday']);
  assert.equal(groups.length, 3);
  assert.equal(groups[1].sessions[0].session_id, '24-23');
});

test('a row is named by its first message, else its folder', () => {
  assert.equal(rowTitle({ title: 'Fix the login', workspace: 'app' }), 'Fix the login');
  assert.equal(rowTitle({ workspace: 'app' }), 'app');
});

test('the last few sessions stay open, the current one always', () => {
  let open = [];
  for (let n = 0; n < MAX_OPEN + 2; n += 1) open = keepOpened(open, `s${n}`);
  assert.equal(open.length, MAX_OPEN);
  assert.equal(open.at(-1), `s${MAX_OPEN + 1}`);
  assert.ok(!open.includes('s0'));
  const again = keepOpened(open, open[0]);
  assert.deepEqual([...again].sort(), [...open].sort(), 'revisiting reorders, never duplicates');
  assert.deepEqual(keepOpened(open, ''), open);
});

test('each session has its own window that stays mounted', () => {
  const app = read('src/features/code/CodeApp.jsx');
  assert.match(app, /<SessionWindow\s+key=\{id/);
  assert.match(app, /hidden=\{id !== sessionId\}/);
  assert.match(app, /if \(!sessionId \|\| !active \|\| view !== 'ide'\) return undefined;/, 'only the shown window takes shortcuts');
  assert.match(app, /<SessionList/);
  assert.match(app, /Open in IDE/);
});

test('the list has a new-agent button and marks working sessions', () => {
  const list = read('src/features/code/agent/SessionList.jsx');
  assert.match(list, /> New</);
  assert.match(list, /aria-label="Working"/);
  assert.match(list, /aria-current=/);
});
