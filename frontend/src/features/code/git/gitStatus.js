// Git status from the driver, shaped for the Source control panel and the file tree.

const EMPTY = Object.freeze({ staged: [], changes: [], conflicts: [] });
const RANK = { modified: 1, added: 2, conflict: 3 };

/** Split status entries into Staged, Changes and Conflicts. A file can be in both Staged and Changes. */
export function groupStatus(status) {
  if (!status?.is_repo || !Array.isArray(status.entries)) return { ...EMPTY };
  const out = { staged: [], changes: [], conflicts: [] };
  for (const e of status.entries) {
    const file = (code) => ({ path: e.path, origPath: e.orig_path || null, code });
    if (e.unstaged === 'C') { out.conflicts.push(file('C')); continue; }
    if (e.staged) out.staged.push(file(e.staged));
    if (e.unstaged) out.changes.push(file(e.unstaged));
  }
  return out;
}

function markOf(e) {
  if (e.unstaged === 'C') return 'conflict';
  if (e.unstaged === 'U' || e.staged === 'A' || e.staged === 'R') return 'added';
  if ((e.staged === 'D' && !e.unstaged) || e.unstaged === 'D') return null; // no longer in the tree
  return 'modified';
}

/** path -> 'modified' | 'added' | 'conflict', for files and every folder above them. */
export function treeMarks(status) {
  const marks = new Map();
  if (!status?.is_repo || !Array.isArray(status.entries)) return marks;
  const put = (path, mark) => {
    if (!marks.has(path) || RANK[mark] > RANK[marks.get(path)]) marks.set(path, mark);
  };
  for (const e of status.entries) {
    const mark = markOf(e);
    if (!mark) continue;
    put(e.path, mark);
    const parts = e.path.split('/');
    for (let i = 1; i < parts.length; i += 1) put(parts.slice(0, i).join('/'), mark);
  }
  return marks;
}

export function isProtectedBranch(name) {
  return name === 'main' || name === 'master';
}
