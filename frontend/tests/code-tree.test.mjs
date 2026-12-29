import { test } from 'node:test';
import assert from 'node:assert/strict';

// The file tree's state: folders load as they open; writes mark them stale.
const { initialTree, reduceTree, childrenOf, needsLoad, knownFiles } = await import('../src/features/code/explorer/tree.js');

const run = (...actions) => actions.reduce(reduceTree, initialTree);
const rootEntries = [
  { path: 'src/', type: 'dir' },
  { path: 'README.md', type: 'file', size: 10 },
  { path: 'app.py', type: 'file', size: 5 },
  { path: 'Docs/', type: 'dir' },
];

test('loading the root lists folders first, then files, by name ignoring case', () => {
  const s = run({ type: 'loading', path: '.' }, { type: 'loaded', path: '.', entries: rootEntries });
  assert.equal(s.rootLoaded, true);
  assert.deepEqual(childrenOf(s, '.').map((n) => [n.name, n.type]),
    [['Docs', 'folder'], ['src', 'folder'], ['app.py', 'file'], ['README.md', 'file']]);
});

test('a folder opened before its children load needs loading; loading fills it', () => {
  let s = run({ type: 'loaded', path: '.', entries: rootEntries }, { type: 'toggle', path: 'src' });
  assert.equal(s.nodes.src.expanded, true);
  assert.equal(needsLoad(s, 'src'), true);
  s = reduceTree(s, { type: 'loading', path: 'src' });
  assert.equal(needsLoad(s, 'src'), false); // already on its way
  s = reduceTree(s, { type: 'loaded', path: 'src', entries: [{ path: 'src/main.py', type: 'file' }] });
  assert.deepEqual(childrenOf(s, 'src').map((n) => n.path), ['src/main.py']);
  assert.equal(reduceTree(s, { type: 'toggle', path: 'src' }).nodes.src.expanded, false);
});

test('a failed load keeps the error on the folder', () => {
  const s = run({ type: 'loaded', path: '.', entries: rootEntries }, { type: 'failed', path: 'src', error: 'not_a_folder' });
  assert.equal(s.nodes.src.error, 'not_a_folder');
  assert.equal(s.nodes.src.loading, false);
});

test('a write marks the folder that holds it stale', () => {
  let s = run({ type: 'loaded', path: '.', entries: rootEntries },
    { type: 'loaded', path: 'src', entries: [{ path: 'src/main.py', type: 'file' }] });
  s = reduceTree(s, { type: 'invalidate', paths: ['src/new.py', 'top.txt'] });
  assert.equal(s.nodes.src.loaded, false);
  assert.equal(s.rootLoaded, false);
  assert.equal(needsLoad({ ...s, nodes: { ...s.nodes, src: { ...s.nodes.src, expanded: true } } }, 'src'), true);
});

test('knownFiles lists every loaded file path; reset clears everything', () => {
  const s = run({ type: 'loaded', path: '.', entries: rootEntries },
    { type: 'loaded', path: 'src', entries: [{ path: 'src/main.py', type: 'file' }, { path: 'src/lib/', type: 'dir' }] });
  assert.deepEqual(knownFiles(s).sort(), ['README.md', 'app.py', 'src/main.py']);
  assert.deepEqual(reduceTree(s, { type: 'reset' }), initialTree);
});

test('refreshAll marks every loaded folder stale but keeps what is open', () => {
  let s = run({ type: 'loaded', path: '.', entries: rootEntries }, { type: 'toggle', path: 'src' },
    { type: 'loaded', path: 'src', entries: [{ path: 'src/main.py', type: 'file' }] });
  s = reduceTree(s, { type: 'refreshAll' });
  assert.equal(s.rootLoaded, false);
  assert.equal(s.nodes.src.loaded, false);
  assert.equal(s.nodes.src.expanded, true);
  assert.equal(needsLoad(s, 'src'), true);
});

test('a folder that failed to load is not retried until refreshed', () => {
  let s = run({ type: 'loaded', path: '.', entries: rootEntries }, { type: 'toggle', path: 'src' },
    { type: 'loading', path: 'src' }, { type: 'failed', path: 'src', error: 'driver_disconnected' });
  assert.equal(needsLoad(s, 'src'), false);
  const root = run({ type: 'loading', path: '.' }, { type: 'failed', path: '.', error: 'timeout' });
  assert.equal(needsLoad(root, '.'), false);
  s = reduceTree(s, { type: 'refreshAll' });
  assert.equal(needsLoad(s, 'src'), true);
  assert.equal(needsLoad(reduceTree(root, { type: 'refreshAll' }), '.'), true);
});
