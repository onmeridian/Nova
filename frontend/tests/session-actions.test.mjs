import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { keepsNativeMenu } from '../src/desktop/desktop.js';

const read = (file) => fs.readFileSync(new URL(`../${file}`, import.meta.url), 'utf8');

test('a session can be renamed or removed from its own menu', () => {
  const list = read('src/features/code/agent/SessionList.jsx');
  assert.match(list, /onContextMenu/);
  assert.match(list, /Rename/);
  assert.match(list, /Remove/);
  assert.match(list, /for good/, 'removing says it cannot be undone');
  const api = read('src/features/code/codeApi.js');
  assert.match(api, /method: 'PUT'/);
  assert.match(api, /method: 'DELETE'/);
});

test('it says New, not New agent', () => {
  assert.doesNotMatch(read('src/features/code/agent/SessionList.jsx'), /New agent/);
  assert.doesNotMatch(read('src/features/code/CodeApp.jsx'), /New agent/);
});

test("the desktop app keeps the browser's right-click menu only where text is edited or selected", () => {
  const at = (editable) => ({ closest: () => (editable ? {} : null) });
  assert.equal(keepsNativeMenu(at(true), ''), true);
  assert.equal(keepsNativeMenu(at(false), 'some words'), true);
  assert.equal(keepsNativeMenu(at(false), ''), false);
  assert.match(read('src/App.jsx'), /keepsNativeMenu/);
});
