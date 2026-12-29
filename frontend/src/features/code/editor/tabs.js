// ─── Nova Code editor tabs ──────────────────────────────────
// A pure reducer. File tabs hold the text as loaded (savedText + sha256) and as
// edited (text). A write by anyone else marks a dirty tab as conflicting instead
// of reloading it, so unsaved work is never lost. Review tabs show an agent edit.

export const MAX_OPEN_CHARS = 900 * 1024;

export const initialTabs = Object.freeze({ tabs: [], active: null });

const fileId = (path) => `file:${path}`;
const diffId = (approvalId) => `diff:${approvalId}`;

export const isDirty = (tab) => tab?.kind === 'file' && tab.status === 'ready' && tab.text !== tab.savedText;

function newFileTab(path, pin) {
  return {
    id: fileId(path), kind: 'file', path, preview: !pin, status: 'loading', error: null,
    text: '', savedText: '', sha256: null, eol: null, readOnly: false, readOnlyReason: null,
    saving: false, conflict: null, needsReload: false,
  };
}

function fromRead(result) {
  const content = String(result?.content ?? '');
  if (result?.binary) return { status: 'binary', text: '', savedText: '' };
  if (content.length > MAX_OPEN_CHARS) return { status: 'tooBig', text: '', savedText: '' };
  return {
    status: 'ready', text: content, savedText: content, sha256: result?.sha256 ?? null, eol: result?.eol ?? null,
    // Not UTF-8: saving would corrupt it. Mixed line endings: the editor would normalise them.
    readOnly: result?.utf8 === false || result?.eol === 'mixed',
    readOnlyReason: result?.utf8 === false ? 'encoding' : result?.eol === 'mixed' ? 'mixed' : null,
    error: null, conflict: null, needsReload: false,
  };
}

const patch = (state, id, change) => ({
  ...state, tabs: state.tabs.map((t) => (t.id === id ? { ...t, ...(typeof change === 'function' ? change(t) : change) } : t)),
});

export function reduceTabs(state, action) {
  switch (action?.type) {
    case 'open': {
      const id = fileId(action.path);
      if (state.tabs.some((t) => t.id === id)) {
        const next = action.pin ? patch(state, id, { preview: false }) : state;
        return { ...next, active: id };
      }
      const tab = newFileTab(action.path, action.pin);
      const previewIndex = action.pin ? -1 : state.tabs.findIndex((t) => t.kind === 'file' && t.preview && !isDirty(t));
      const tabs = [...state.tabs];
      if (previewIndex >= 0) tabs[previewIndex] = tab;
      else tabs.push(tab);
      return { tabs, active: id };
    }
    case 'loaded':
    case 'reloaded':
      return patch(state, fileId(action.path), fromRead(action.result));
    case 'failed':
      return patch(state, fileId(action.path), { status: 'error', error: String(action.error || 'error') });
    case 'edit':
      return patch(state, action.id, { text: action.text, preview: false });
    case 'saving':
      return patch(state, action.id, { saving: true });
    case 'saved':
      return patch(state, action.id, { saving: false, savedText: action.text, sha256: action.sha256, conflict: null });
    case 'saveFailed':
      return patch(state, action.id, { saving: false });
    case 'saveConflict':
      return patch(state, action.id, { saving: false, conflict: 'disk' });
    case 'fsChanged': {
      const paths = new Set(action.paths || []);
      return {
        ...state,
        tabs: state.tabs.map((t) => {
          // A tab that is saving is hearing about its own write.
          if (t.kind !== 'file' || !paths.has(t.path) || t.saving || t.status !== 'ready') return t;
          return isDirty(t) ? { ...t, conflict: 'disk' } : { ...t, needsReload: true };
        }),
      };
    }
    case 'openDiff': {
      const id = diffId(action.approvalId);
      if (state.tabs.some((t) => t.id === id)) return { ...state, active: id };
      const tab = {
        id, kind: 'diff', path: action.path, approvalId: action.approvalId,
        before: action.before ?? null, after: action.after ?? null, diff: action.diff || '',
      };
      return { tabs: [...state.tabs, tab], active: id };
    }
    case 'openGitDiff': {
      // Read-only: what git sees for one file, staged (last commit → staged) or not (staged → on disk).
      const id = `git:${action.staged ? 's' : 'w'}:${action.path}`;
      const tab = {
        id, kind: 'diff', git: true, staged: Boolean(action.staged), path: action.path, approvalId: null,
        before: action.before ?? '', after: action.after ?? '', diff: '',
      };
      const exists = state.tabs.some((t) => t.id === id);
      return { tabs: exists ? state.tabs.map((t) => (t.id === id ? tab : t)) : [...state.tabs, tab], active: id };
    }
    case 'closeDiff':
      return reduceTabs(state, { type: 'close', id: diffId(action.approvalId) });
    case 'close': {
      const index = state.tabs.findIndex((t) => t.id === action.id);
      if (index < 0) return state;
      const tabs = state.tabs.filter((t) => t.id !== action.id);
      let active = state.active;
      if (active === action.id) active = (tabs[index] || tabs[index - 1] || null)?.id ?? null;
      return { tabs, active };
    }
    case 'activate':
      return state.tabs.some((t) => t.id === action.id) ? { ...state, active: action.id } : state;
    case 'reset':
      return initialTabs;
    default:
      return state;
  }
}

export function tabsToRecheck(state) {
  return state.tabs.filter((t) => t.kind === 'file' && t.status === 'ready' && !t.saving && !isDirty(t)).map((t) => t.path);
}
