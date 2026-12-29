// ─── Nova Code file tree state ─────────────────────────────
// A pure reducer over the connected folder. Folders load one level at a time
// when opened (list_dir depth 1); a write marks the folder holding it stale.
// Paths are relative to the folder root, "/"-separated; the root itself is ".".

export const initialTree = Object.freeze({ nodes: {}, rootLoaded: false, rootLoading: false, rootError: null });

export const parentOf = (path) => {
  const i = path.lastIndexOf('/');
  return i < 0 ? '.' : path.slice(0, i);
};

const nameOf = (path) => path.slice(path.lastIndexOf('/') + 1);

const isUnder = (path, folder) => folder === '.' || path.startsWith(`${folder}/`);

function setFolder(state, path, change) {
  if (path === '.') {
    const map = { loaded: 'rootLoaded', loading: 'rootLoading', error: 'rootError' };
    const next = { ...state };
    for (const [k, v] of Object.entries(change)) if (k in map) next[map[k]] = v;
    return next;
  }
  const node = state.nodes[path];
  if (!node) return state;
  return { ...state, nodes: { ...state.nodes, [path]: { ...node, ...change } } };
}

function applyEntries(state, folder, entries) {
  const listed = new Map();
  for (const entry of entries || []) {
    const isFolder = entry.type === 'dir' || String(entry.path).endsWith('/');
    const path = String(entry.path).replace(/\/+$/, '');
    if (!path || !isUnder(path, folder)) continue;
    listed.set(path, isFolder ? 'folder' : 'file');
  }
  const nodes = {};
  for (const [path, node] of Object.entries(state.nodes)) {
    // Drop direct children that are gone (and everything under them).
    const child = folder === '.' ? path.split('/')[0] : path.startsWith(`${folder}/`) ? `${folder}/${path.slice(folder.length + 1).split('/')[0]}` : null;
    if (child && !listed.has(child)) continue;
    nodes[path] = node;
  }
  for (const [path, type] of listed) {
    nodes[path] = nodes[path] && nodes[path].type === type ? nodes[path] : {
      path, name: nameOf(path), type, loaded: false, expanded: false, loading: false, error: null,
    };
  }
  return { ...state, nodes };
}

export function reduceTree(state, action) {
  switch (action?.type) {
    case 'loading':
      return setFolder(state, action.path, { loading: true, error: null });
    case 'loaded':
      return setFolder(applyEntries(state, action.path, action.entries), action.path,
        { loaded: true, loading: false, error: null });
    case 'failed':
      return setFolder(state, action.path, { loading: false, error: String(action.error || 'error') });
    case 'toggle': {
      const node = state.nodes[action.path];
      return node && node.type === 'folder' ? setFolder(state, action.path, { expanded: !node.expanded }) : state;
    }
    case 'invalidate': {
      let next = state;
      for (const path of action.paths || []) next = setFolder(next, parentOf(path), { loaded: false, error: null });
      return next;
    }
    case 'refreshAll': {
      const nodes = {};
      for (const [path, node] of Object.entries(state.nodes)) nodes[path] = node.type === 'folder' ? { ...node, loaded: false, error: null } : node;
      return { ...state, nodes, rootLoaded: false, rootError: null };
    }
    case 'reset':
      return initialTree;
    default:
      return state;
  }
}

export function needsLoad(state, path) {
  // A failed folder waits for refreshAll (or a write in it) instead of retrying on every render.
  if (path === '.') return !state.rootLoaded && !state.rootLoading && !state.rootError;
  const node = state.nodes[path];
  return Boolean(node && node.type === 'folder' && node.expanded && !node.loaded && !node.loading && !node.error);
}

const byFolderThenName = (a, b) => (a.type === b.type ? 0 : a.type === 'folder' ? -1 : 1)
  || a.name.toLowerCase().localeCompare(b.name.toLowerCase());

export function childrenOf(state, path) {
  return Object.values(state.nodes).filter((n) => parentOf(n.path) === path).sort(byFolderThenName);
}

export function knownFiles(state) {
  return Object.values(state.nodes).filter((n) => n.type === 'file').map((n) => n.path);
}
