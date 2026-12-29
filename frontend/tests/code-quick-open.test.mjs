import { test } from 'node:test';
import assert from 'node:assert/strict';

// Ctrl+P: every typed character appears in order, case ignored; shorter paths first.
const { fuzzyFilter, MAX_QUICK_OPEN } = await import('../src/features/code/editor/fuzzy.js');

const files = ['src/app.py', 'src/api/routes.py', 'README.md', 'tests/test_app.py', 'docs/a/p/p.txt'];

test('matches characters in order, ignoring case', () => {
  assert.deepEqual(fuzzyFilter(files, 'APP'), ['src/app.py', 'docs/a/p/p.txt', 'src/api/routes.py', 'tests/test_app.py']);
  assert.deepEqual(fuzzyFilter(files, 'rts'), ['src/api/routes.py']);
  assert.deepEqual(fuzzyFilter(files, 'zzz'), []);
});

test('an empty query lists files, shortest first, capped', () => {
  const many = Array.from({ length: 80 }, (_, i) => `f${String(i).padStart(3, '0')}.txt`);
  assert.equal(fuzzyFilter(many, '').length, MAX_QUICK_OPEN);
  assert.equal(MAX_QUICK_OPEN, 50);
  assert.deepEqual(fuzzyFilter(['bb/c', 'a'], ''), ['a', 'bb/c']);
});
