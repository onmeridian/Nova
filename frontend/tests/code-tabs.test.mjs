import { test } from 'node:test';
import assert from 'node:assert/strict';

// Editor tabs: opening, editing, saving, and what happens when the file changes on disk.
const { initialTabs, reduceTabs, isDirty, tabsToRecheck, MAX_OPEN_CHARS } = await import('../src/features/code/editor/tabs.js');
const { languageFor } = await import('../src/features/code/editor/languages.js');

const run = (...actions) => actions.reduce(reduceTabs, initialTabs);
const read = (content, extra = {}) => ({ content, sha256: `sha-${content.length}`, binary: false, utf8: true, eol: 'lf', ...extra });
const tab = (s, path) => s.tabs.find((t) => t.path === path && t.kind === 'file');
const ready = (path, content = 'x = 1\n') => [{ type: 'open', path, pin: true }, { type: 'loaded', path, result: read(content) }];

test('a preview tab is replaced by the next preview; pinned tabs stay', () => {
  let s = run({ type: 'open', path: 'a.py', pin: false });
  assert.equal(tab(s, 'a.py').preview, true);
  s = reduceTabs(s, { type: 'open', path: 'b.py', pin: false });
  assert.deepEqual(s.tabs.map((t) => t.path), ['b.py']);
  s = reduceTabs(s, { type: 'open', path: 'c.py', pin: true });
  s = reduceTabs(s, { type: 'open', path: 'd.py', pin: false });
  assert.deepEqual(s.tabs.map((t) => t.path), ['d.py', 'c.py']); // the preview is replaced in place
  assert.equal(s.active, tab(s, 'd.py').id);
});

test('opening an open file activates it; editing pins it and makes it dirty', () => {
  let s = run({ type: 'open', path: 'a.py', pin: false }, { type: 'loaded', path: 'a.py', result: read('x') });
  s = reduceTabs(s, { type: 'open', path: 'a.py', pin: false });
  assert.equal(s.tabs.length, 1);
  const id = tab(s, 'a.py').id;
  assert.equal(isDirty(tab(s, 'a.py')), false);
  s = reduceTabs(s, { type: 'edit', id, text: 'y' });
  assert.equal(tab(s, 'a.py').preview, false);
  assert.equal(isDirty(tab(s, 'a.py')), true);
});

test('loads mark large, binary and non-UTF-8 files', () => {
  const s = run({ type: 'open', path: 'big', pin: true }, { type: 'loaded', path: 'big', result: read('x'.repeat(MAX_OPEN_CHARS + 1)) },
    { type: 'open', path: 'bin', pin: true }, { type: 'loaded', path: 'bin', result: read('', { binary: true }) },
    { type: 'open', path: 'lat', pin: true }, { type: 'loaded', path: 'lat', result: read('caf�', { utf8: false }) },
    { type: 'open', path: 'gone', pin: true }, { type: 'failed', path: 'gone', error: 'not_found' });
  assert.equal(MAX_OPEN_CHARS, 900 * 1024);
  assert.equal(tab(s, 'big').status, 'tooBig');
  assert.equal(tab(s, 'bin').status, 'binary');
  assert.equal(tab(s, 'lat').readOnly, true);
  assert.equal(tab(s, 'lat').status, 'ready');
  assert.deepEqual([tab(s, 'gone').status, tab(s, 'gone').error], ['error', 'not_found']);
});

test('fs.event on a dirty tab marks a conflict, never reloads', () => {
  let s = run(...ready('a.py'));
  const id = tab(s, 'a.py').id;
  s = reduceTabs(s, { type: 'edit', id, text: 'mine' });
  s = reduceTabs(s, { type: 'fsChanged', paths: ['a.py'] });
  assert.equal(tab(s, 'a.py').conflict, 'disk');
  assert.equal(tab(s, 'a.py').text, 'mine');
  assert.equal(tab(s, 'a.py').needsReload, false);
});

test('fs.event on a clean tab asks for a reload, which replaces the text', () => {
  let s = run(...ready('a.py'));
  s = reduceTabs(s, { type: 'fsChanged', paths: ['a.py', 'other.py'] });
  assert.equal(tab(s, 'a.py').needsReload, true);
  s = reduceTabs(s, { type: 'reloaded', path: 'a.py', result: read('x = 2\n') });
  assert.deepEqual([tab(s, 'a.py').text, tab(s, 'a.py').needsReload, isDirty(tab(s, 'a.py'))], ['x = 2\n', false, false]);
});

test("your own save's fs.event is not a conflict", () => {
  let s = run(...ready('a.py'));
  const id = tab(s, 'a.py').id;
  s = reduceTabs(s, { type: 'edit', id, text: 'saved text' });
  s = reduceTabs(s, { type: 'saving', id });
  s = reduceTabs(s, { type: 'fsChanged', paths: ['a.py'] });
  s = reduceTabs(s, { type: 'saved', id, sha256: 'new', text: 'saved text' });
  const t = tab(s, 'a.py');
  assert.deepEqual([t.conflict, t.saving, t.savedText, t.sha256, isDirty(t)], [null, false, 'saved text', 'new', false]);
});

test('a refused save marks the conflict; a failed save just stops saving', () => {
  let s = run(...ready('a.py'));
  const id = tab(s, 'a.py').id;
  s = reduceTabs(s, { type: 'saving', id });
  assert.equal(reduceTabs(s, { type: 'saveConflict', id }).tabs[0].conflict, 'disk');
  assert.equal(reduceTabs(s, { type: 'saveFailed', id }).tabs[0].saving, false);
});

test('tabsToRecheck lists clean, ready file tabs only', () => {
  let s = run(...ready('a.py'), ...ready('b.py'), { type: 'open', path: 'c.py', pin: true });
  s = reduceTabs(s, { type: 'edit', id: tab(s, 'b.py').id, text: 'dirty' });
  assert.deepEqual(tabsToRecheck(s), ['a.py']);
});

test('closing the active tab activates its neighbour', () => {
  let s = run(...ready('a.py'), ...ready('b.py'), ...ready('c.py'));
  s = reduceTabs(s, { type: 'activate', id: tab(s, 'b.py').id });
  s = reduceTabs(s, { type: 'close', id: tab(s, 'b.py').id });
  assert.equal(s.active, tab(s, 'c.py').id);
  s = reduceTabs(s, { type: 'close', id: tab(s, 'c.py').id });
  assert.equal(s.active, tab(s, 'a.py').id);
  s = reduceTabs(s, { type: 'close', id: tab(s, 'a.py').id });
  assert.equal(s.active, null);
});

test('one review tab per approval', () => {
  const diff = { type: 'openDiff', approvalId: 'ap1', path: 'a.py', before: 'a', after: 'b', diff: '-a\n+b' };
  let s = run(diff, ...ready('x.py'), diff);
  assert.equal(s.tabs.filter((t) => t.kind === 'diff').length, 1);
  assert.equal(s.active, 'diff:ap1');
  s = reduceTabs(s, { type: 'closeDiff', approvalId: 'ap1' });
  assert.equal(s.tabs.some((t) => t.kind === 'diff'), false);
});

test('languageFor maps extensions to Monaco languages', () => {
  const cases = { 'a.py': 'python', 'a.js': 'javascript', 'a.jsx': 'javascript', 'a.mjs': 'javascript', 'a.cjs': 'javascript',
    'a.ts': 'typescript', 'a.tsx': 'typescript', 'a.json': 'json', 'README.md': 'markdown', 'a.html': 'html',
    'a.css': 'css', 'a.yml': 'yaml', 'a.YAML': 'yaml', Makefile: 'plaintext', 'a.unknown': 'plaintext' };
  for (const [path, lang] of Object.entries(cases)) assert.equal(languageFor(path), lang, path);
});

test('files with mixed line endings open read-only (the editor would normalise them)', () => {
  const s = run({ type: 'open', path: 'm.txt', pin: true }, { type: 'loaded', path: 'm.txt', result: read('a\r\nb\n', { eol: 'mixed' }) });
  assert.equal(tab(s, 'm.txt').readOnly, true);
  assert.equal(tab(s, 'm.txt').readOnlyReason, 'mixed');
});
