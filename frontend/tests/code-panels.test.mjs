import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { PANELS, panelForKey } from '../src/features/code/agent/shortcuts.js';

const read = (p) => fs.readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const key = (code, extra = {}) => ({ code, ctrlKey: true, metaKey: false, shiftKey: false, altKey: false, ...extra });

test('each panel has its shortcut, whatever the keyboard layout', () => {
  assert.deepEqual(PANELS.map((p) => [p.id, p.keys]), [
    ['changes', 'Ctrl+Shift+D'], ['browser', 'Ctrl+Shift+B'], ['files', 'Ctrl+Shift+F'],
    ['terminal', 'Ctrl+`'], ['side', 'Ctrl+;'],
  ]);
  assert.equal(panelForKey(key('KeyD', { shiftKey: true })), 'changes');
  assert.equal(panelForKey(key('KeyB', { shiftKey: true })), 'browser');
  assert.equal(panelForKey(key('KeyF', { shiftKey: true })), 'files');
  assert.equal(panelForKey(key('Backquote')), 'terminal');
  assert.equal(panelForKey(key('Semicolon', { ctrlKey: false, metaKey: true })), 'side');
});

test('typing and other shortcuts open nothing', () => {
  for (const event of [key('KeyD'), key('KeyD', { shiftKey: true, ctrlKey: false }), key('KeyF', { shiftKey: true, altKey: true }),
    key('Semicolon', { shiftKey: true }), key('KeyP')]) assert.equal(panelForKey(event), null);
});

test('a closed panel stays mounted, so a terminal keeps running', () => {
  const layout = read('src/features/code/agent/AgentLayout.jsx');
  assert.match(layout, /hidden=\{p\.id !== panel\}/);
  assert.match(layout, /collapse\(\)/);
  const app = read('src/features/code/CodeApp.jsx');
  assert.match(app, /<AgentLayout/);
  assert.match(app, /addEventListener\('keydown', onKey, true\)/, 'works from inside the editor and terminal');
});

test('a keyboard that reports no physical key is matched by its character', () => {
  assert.equal(panelForKey(key('', { key: '`' })), 'terminal');
  assert.equal(panelForKey(key('', { key: ';' })), 'side');
  assert.equal(panelForKey(key('', { key: 'D', shiftKey: true })), 'changes');
  assert.equal(panelForKey(key('', { key: 'x' })), null);
});
