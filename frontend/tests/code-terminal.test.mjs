import { test } from 'node:test';
import assert from 'node:assert/strict';

// The command terminal's line editing, history, cd and prompt.
const { initialTerminal, reduceTerminal, submitLine, parseCd, joinCwd, promptFor, MAX_HISTORY } =
  await import('../src/features/code/terminal/terminal.js');

const typed = (state, text) => reduceTerminal(state, { type: 'type', text });
const key = (state, k) => reduceTerminal(state, { type: 'key', key: k });

test('typing and Enter submits the line and records history', () => {
  let s = typed(initialTerminal, 'ls -la');
  s = key(s, 'Backspace');
  assert.equal(s.line, 'ls -l');
  const { state, submit } = submitLine(s);
  assert.equal(submit, 'ls -l');
  assert.equal(state.line, '');
  assert.deepEqual(state.history, ['ls -l']);
});

test('pasting keeps only the first line', () => {
  assert.equal(typed(initialTerminal, 'echo a\r\necho b').line, 'echo a');
});

test('Up and Down walk the history', () => {
  let s = initialTerminal;
  for (const cmd of ['one', 'two', 'three']) s = submitLine(typed(s, cmd)).state;
  s = key(s, 'ArrowUp');
  assert.equal(s.line, 'three');
  s = key(key(s, 'ArrowUp'), 'ArrowUp');
  assert.equal(s.line, 'one');
  s = key(s, 'ArrowUp'); // stays at the oldest
  assert.equal(s.line, 'one');
  s = key(s, 'ArrowDown');
  assert.equal(s.line, 'two');
  s = key(key(s, 'ArrowDown'), 'ArrowDown');
  assert.deepEqual([s.line, s.historyIndex], ['', null]);
});

test('history skips blanks and immediate repeats, and keeps the last 100', () => {
  let s = initialTerminal;
  for (const cmd of ['a', 'a', '   ', 'b']) s = submitLine(typed(s, cmd)).state;
  assert.deepEqual(s.history, ['a', 'b']);
  for (let i = 0; i < 150; i += 1) s = submitLine(typed(s, `c${i}`)).state;
  assert.equal(MAX_HISTORY, 100);
  assert.equal(s.history.length, 100);
  assert.equal(s.history.at(-1), 'c149');
});

test('while a command runs, typing and Enter are ignored', () => {
  let s = reduceTerminal(initialTerminal, { type: 'started', callId: 'ui-1' });
  assert.equal(typed(s, 'x').line, '');
  assert.equal(key(s, 'ArrowUp'), s);
  assert.equal(submitLine(s).submit, null);
  s = reduceTerminal(s, { type: 'finished' });
  assert.equal(s.running, null);
});

test('parseCd recognises cd and its target', () => {
  assert.equal(parseCd('ls'), null);
  assert.equal(parseCd('cdx'), null);
  assert.deepEqual(parseCd('cd'), { target: '/' });
  assert.deepEqual(parseCd('  cd /  '), { target: '/' });
  assert.deepEqual(parseCd('cd ..'), { target: '..' });
  assert.deepEqual(parseCd('cd "my dir/sub"'), { target: 'my dir/sub' });
  assert.deepEqual(parseCd('cd src\\lib'), { target: 'src\\lib' });
});

test('joinCwd resolves relative and absolute targets and never leaves the folder', () => {
  assert.equal(joinCwd('.', '..'), null);
  assert.equal(joinCwd('src', '..'), '.');
  assert.equal(joinCwd('src', 'a/../b'), 'src/b');
  assert.equal(joinCwd('src/b', '/'), '.');
  assert.equal(joinCwd('src', '/docs'), 'docs');
  assert.equal(joinCwd('.', 'src\\lib'), 'src/lib');
  assert.equal(joinCwd('src', '../../x'), null);
  assert.equal(joinCwd('src', './.'), 'src');
});

test('the prompt shows the folder and where you are in it', () => {
  assert.equal(promptFor('.', 'demo-repo'), 'demo-repo › ');
  assert.equal(promptFor('src', 'demo-repo'), 'demo-repo/src › ');
});

test('a Stop button stops the running command when Ctrl+C cannot reach the page', async () => {
  const { readFileSync } = await import('node:fs');
  const src = readFileSync(new URL('../src/features/code/terminal/TerminalPane.jsx', import.meta.url), 'utf8');
  assert.match(src, /\{runningId && \(/);
  assert.match(src, /onClick=\{\(\) => fs\?\.cancel\(runningId\)\}/);
  assert.match(src, />\s*Stop\s*</);
});

test('the prompt is redrawn when the folder name arrives', async () => {
  const { readFileSync } = await import('node:fs');
  const src = readFileSync(new URL('../src/features/code/terminal/TerminalPane.jsx', import.meta.url), 'utf8');
  assert.match(src, /useEffect\(\(\) => \{ latest\.current\.redrawIdle\?\.\(\); \}, \[folderName\]\);/);
});

test('render-time props are merged into latest, so hooks set by the terminal survive re-renders', async () => {
  const { readFileSync } = await import('node:fs');
  const src = readFileSync(new URL('../src/features/code/terminal/TerminalPane.jsx', import.meta.url), 'utf8');
  assert.doesNotMatch(src, /latest\.current = \{/);
  assert.match(src, /Object\.assign\(latest\.current, \{ fs, folderName, driverConnected, onCommandDone \}\)/);
});
