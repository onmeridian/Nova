import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { keepOpened, MAX_OPEN } from '../src/features/code/agent/sessions.js';

const read = (p) => fs.readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const app = () => read('src/features/code/CodeApp.jsx');

test('editor shortcuts belong to their own editor, not the whole page', () => {
  const editor = read('src/features/code/editor/EditorArea.jsx');
  assert.doesNotMatch(editor, /\.addCommand\(/, 'addCommand is page-wide: Ctrl+Enter could approve another session\'s edit');
  assert.match(editor, /addAction\(/);
  assert.match(editor, /actions\.forEach\(\(a\) => a\.dispose\(\)\)/);
});

test('a session with unsaved work is never dropped to make room', () => {
  let open = [];
  for (let n = 0; n < MAX_OPEN; n += 1) open = keepOpened(open, `s${n}`);
  open = keepOpened(open, 'next', new Set(['s0']));
  assert.ok(open.includes('s0') && !open.includes('s1'));
  assert.equal(open.length, MAX_OPEN);
});

test('windows keep their place, and an ended session stays ended', () => {
  assert.match(app(), /\[\.\.\.open\]\.sort\(\)/, 'moving a frame reloads it');
  assert.match(app(), /sessionId === ended \? '' : sessionId/);
});

test('the composer survives a change of view', () => {
  assert.match(app(), /memory=\{composer\.current\}/);
  const panel = read('src/features/code/AgentPanel.jsx');
  assert.match(panel, /useState\(memory\.permission \?\?/);
  assert.match(panel, /Object\.assign\(memory, \{ text, permission, effort, images \}\)/);
});

test('/clear keeps the connected folder', () => {
  assert.match(app(), /if \(driverConnected\) await attachSession\(created\.session_id, sessionId\)/);
});
