import { test } from 'node:test';
import assert from 'node:assert/strict';

// Source control state: grouping git status, file tree marks, and the "new pull request" link.
const { groupStatus, treeMarks, isProtectedBranch } = await import('../src/features/code/git/gitStatus.js');
const { prUrl } = await import('../src/features/code/git/prUrl.js');
const { MESSAGE_TYPES } = await import('../src/features/code/protocol/envelope.js');

const e = (path, staged, unstaged, orig_path = null) => ({ path, orig_path, staged, unstaged });
const status = {
  is_repo: true,
  entries: [
    e('src/a.py', 'M', null), e('src/b.py', null, 'M'), e('both.py', 'M', 'M'),
    e('new/x.py', null, 'U'), e('c.py', null, 'C'), e('n.py', 'R', null, 'o.py'), e('gone.py', 'D', null),
  ],
};

test('groupStatus splits staged, changes and conflicts', () => {
  const g = groupStatus(status);
  assert.deepEqual(g.staged.map((f) => [f.path, f.code]), [['src/a.py', 'M'], ['both.py', 'M'], ['n.py', 'R'], ['gone.py', 'D']]);
  assert.deepEqual(g.changes.map((f) => [f.path, f.code]), [['src/b.py', 'M'], ['both.py', 'M'], ['new/x.py', 'U']]);
  assert.deepEqual(g.conflicts.map((f) => f.path), ['c.py']);
  assert.equal(g.staged[2].origPath, 'o.py');
  assert.deepEqual(groupStatus(null), { staged: [], changes: [], conflicts: [] });
  assert.deepEqual(groupStatus({ is_repo: false, entries: [] }), { staged: [], changes: [], conflicts: [] });
});

test('treeMarks marks files and their folders, conflict > added > modified', () => {
  const m = treeMarks(status);
  assert.equal(m.get('src/a.py'), 'modified');
  assert.equal(m.get('src'), 'modified');
  assert.equal(m.get('new/x.py'), 'added');
  assert.equal(m.get('new'), 'added');
  assert.equal(m.get('c.py'), 'conflict');
  assert.equal(m.get('n.py'), 'added');
  assert.equal(m.has('gone.py'), false); // not in the tree any more
  const mixed = treeMarks({ is_repo: true, entries: [e('d/a.py', 'M', null), e('d/b.py', null, 'U'), e('d/c.py', null, 'C')] });
  assert.equal(mixed.get('d'), 'conflict');
  assert.equal(treeMarks(null).size, 0);
});

test('isProtectedBranch', () => {
  assert.equal(isProtectedBranch('main'), true);
  assert.equal(isProtectedBranch('master'), true);
  assert.equal(isProtectedBranch('feature/main'), false);
});

const ADO = 'https://dev.azure.com/org/proj/_git/repo/pullrequestcreate?sourceRef=feature%2Fx&targetRef=main';
const GH = 'https://github.com/owner/repo/compare/main...feature/x?expand=1';

test('prUrl handles every remote form', () => {
  const base = { defaultBranch: 'main', branch: 'feature/x', upstream: 'origin/feature/x' };
  for (const url of ['https://dev.azure.com/org/proj/_git/repo', 'https://user@dev.azure.com/org/proj/_git/repo',
    'https://org.visualstudio.com/proj/_git/repo', 'https://org.visualstudio.com/DefaultCollection/proj/_git/repo',
    'git@ssh.dev.azure.com:v3/org/proj/repo']) {
    assert.deepEqual(prUrl({ ...base, url }), { href: ADO }, url);
  }
  for (const url of ['https://github.com/owner/repo', 'https://github.com/owner/repo.git', 'git@github.com:owner/repo.git']) {
    assert.deepEqual(prUrl({ ...base, url }), { href: GH }, url);
  }
  assert.equal(prUrl({ ...base, url: 'https://gitlab.com/o/r.git' }), null);
  assert.equal(prUrl({ ...base, url: null }), null);
  assert.deepEqual(prUrl({ ...base, url: 'https://github.com/owner/repo', branch: 'main' }), { reason: 'Switch to a feature branch first' });
  assert.deepEqual(prUrl({ ...base, url: 'https://github.com/owner/repo', upstream: null }), { reason: 'Push the branch first' });
  assert.deepEqual(prUrl({ ...base, url: 'https://github.com/owner/repo', branch: null }), { reason: 'Switch to a feature branch first' });
});

test('envelope knows the commit message types', () => {
  assert.ok(MESSAGE_TYPES.includes('code.commit.suggest'));
  assert.ok(MESSAGE_TYPES.includes('code.commit.suggestion'));
});
