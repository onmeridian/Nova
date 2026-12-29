import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

// Source checks for the editor: nothing from a CDN, heavy packages only on /code,
// and the keyboard shortcuts the design promises.
const ROOT = fileURLToPath(new URL('..', import.meta.url));
const SRC = join(ROOT, 'src');

function files(dir) {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name);
    return statSync(full).isDirectory() ? files(full) : /\.(jsx?|tsx?|mjs)$/.test(name) ? [full] : [];
  });
}

const code = files(SRC).map((path) => ({ path: relative(SRC, path).split(sep).join('/'), text: readFileSync(path, 'utf8') }));

test('nothing under the IDE loads from a CDN', () => {
  for (const { path, text } of code.filter((f) => f.path.startsWith('features/code/'))) {
    assert.doesNotMatch(text, /cdn|jsdelivr|unpkg/i, path);
  }
});

test('monaco-editor and xterm are imported only under features/code', () => {
  for (const { path, text } of code) {
    if (/from ['"](monaco-editor|@xterm\/)/.test(text) || /import\(['"]monaco-editor/.test(text)) {
      assert.ok(path.startsWith('features/code/'), `${path} imports Monaco or xterm`);
    }
  }
});

test('the editor handles Ctrl+S, Ctrl+P and Ctrl+Enter in review tabs', () => {
  const editor = readFileSync(join(SRC, 'features/code/editor/EditorArea.jsx'), 'utf8');
  assert.match(editor, /KeyCode\.KeyS/);
  assert.match(editor, /KeyCode\.KeyP/);
  assert.match(editor, /KeyCode\.Enter/);
  assert.match(editor, /Changed on disk/);
  assert.match(editor, /expected_sha256/);
});

test('the inactive editor is taken out of layout, not just made invisible', () => {
  // Monaco sets visibility on its own children, so a visibility:hidden editor
  // still catches clicks over the visible one. display:none removes it.
  const src = readFileSync(new URL('../src/features/code/editor/EditorArea.jsx', import.meta.url), 'utf8');
  assert.doesNotMatch(src, /visibility: shows(Diff)?Editor/);
  assert.match(src, /ref=\{editorBox\}[^>]*display: showsEditor \? 'block' : 'none'/);
  assert.match(src, /ref=\{diffBox\}[^>]*display: showsDiffEditor \? 'block' : 'none'/);
});

test('the active model is attached again once Monaco has loaded', () => {
  const src = readFileSync(new URL('../src/features/code/editor/EditorArea.jsx', import.meta.url), 'utf8');
  assert.match(src, /\}, \[monaco, activeTab, showsDiffEditor, tabs\]\);/);
});
