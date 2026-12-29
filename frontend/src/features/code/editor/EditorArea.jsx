import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, Circle, Loader2, X } from 'lucide-react';
import { isDirty } from './tabs.js';
import { languageFor } from './languages.js';
import { loadMonaco, monacoTheme } from './monaco.js';

// Editor tabs around one Monaco editor (files) and one Monaco diff editor (agent edits).
// Tab state lives in CodeApp (tabs.js); this component owns Monaco models and file I/O.

const READ_ONLY_NOTE = {
  encoding: "This file isn't UTF-8 text, so it opens read-only to avoid corrupting it.",
  mixed: 'This file mixes Windows and Unix line endings, so it opens read-only to keep them as they are.',
};

const button = 'rounded px-2 py-0.5 text-xs font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent';

export default function EditorArea({ fs, tabs, dispatch, theme, decisionFor, onDecide, onQuickOpen }) {
  const [monaco, setMonaco] = useState(null);
  const [notice, setNotice] = useState(null);
  const editorBox = useRef(null);
  const diffBox = useRef(null);
  const editorRef = useRef(null);
  const diffRef = useRef(null);
  const models = useRef(new Map()); // tab id -> Monaco model (diff tabs: id + ':a' / ':b')
  const applying = useRef(false); // true while we set a model's text ourselves
  const inFlight = useRef(new Set());
  const latest = useRef({});
  latest.current = { tabs, fs, dispatch, onQuickOpen, onDecide, decisionFor };

  const activeTab = tabs.tabs.find((t) => t.id === tabs.active) || null;

  const save = useCallback(async (tab, { force = false } = {}) => {
    const { fs: client, dispatch: send } = latest.current;
    if (!tab || tab.kind !== 'file' || tab.status !== 'ready' || tab.readOnly || tab.saving || !client) return;
    const text = tab.text;
    send({ type: 'saving', id: tab.id });
    try {
      const args = { path: tab.path, content: text };
      if (!force && tab.sha256) args.expected_sha256 = tab.sha256;
      const data = await client.request('write_file', args);
      send({ type: 'saved', id: tab.id, sha256: data.sha256, text });
      setNotice(null);
    } catch (err) {
      if (err.code === 'changed_on_disk') send({ type: 'saveConflict', id: tab.id });
      else {
        send({ type: 'saveFailed', id: tab.id });
        setNotice(`Couldn't save ${tab.path}: ${err.message}`);
      }
    }
  }, []);

  const decideActiveDiff = useCallback((approved) => {
    const { tabs: state, onDecide: decide, decisionFor: decided } = latest.current;
    const tab = state.tabs.find((t) => t.id === state.active);
    if (tab?.kind === 'diff' && !tab.git && !decided(tab.approvalId)) decide(tab.approvalId, approved);
  }, []);

  // Load Monaco once.
  useEffect(() => {
    let alive = true;
    loadMonaco().then((m) => { if (alive) setMonaco(m); }).catch((err) => setNotice(`The editor failed to load: ${err.message}`));
    return () => { alive = false; };
  }, []);

  // Create the editors once Monaco is here.
  useEffect(() => {
    if (!monaco || !editorBox.current || !diffBox.current) return undefined;
    const { KeyMod, KeyCode } = monaco;
    const editor = monaco.editor.create(editorBox.current, {
      automaticLayout: true, minimap: { enabled: false }, fontSize: 13, scrollBeyondLastLine: false, model: null,
    });
    editor.onDidChangeModelContent(() => {
      if (applying.current) return;
      const model = editor.getModel();
      const id = [...models.current].find(([, m]) => m === model)?.[0];
      const tab = latest.current.tabs.tabs.find((t) => t.id === id);
      if (tab && tab.kind === 'file') {
        const text = model.getValue();
        if (text !== tab.text) latest.current.dispatch({ type: 'edit', id, text });
      }
    });
    const diff = monaco.editor.createDiffEditor(diffBox.current, {
      automaticLayout: true, readOnly: true, originalEditable: false, renderSideBySide: true, minimap: { enabled: false }, fontSize: 13,
    });
    // addAction is scoped to its editor. addCommand is page-wide, and with a window per session
    // that let one session's keys save or approve in another.
    const action = (target, id, key, run) => target.addAction({ id, label: id, keybindings: [KeyMod.CtrlCmd | key], run });
    const actions = [
      action(editor, 'nova.save', KeyCode.KeyS, () => {
        const { tabs: state } = latest.current;
        save(state.tabs.find((t) => t.id === state.active));
      }),
      action(editor, 'nova.quickOpen', KeyCode.KeyP, () => latest.current.onQuickOpen?.()),
      action(editor, 'nova.accept', KeyCode.Enter, () => decideActiveDiff(true)),
      action(diff, 'nova.acceptDiff', KeyCode.Enter, () => decideActiveDiff(true)),
    ];
    editorRef.current = editor;
    diffRef.current = diff;
    const owned = models.current;
    return () => {
      actions.forEach((a) => a.dispose());
      diff.dispose();
      editor.dispose();
      for (const model of owned.values()) model.dispose();
      owned.clear();
    };
  }, [monaco, save, decideActiveDiff]);

  useEffect(() => { if (monaco) monaco.editor.setTheme(monacoTheme(theme)); }, [monaco, theme]);

  // Read files that are opening or need a reload.
  useEffect(() => {
    if (!fs) return;
    for (const tab of tabs.tabs) {
      if (tab.kind !== 'file' || inFlight.current.has(tab.id)) continue;
      const reload = tab.needsReload;
      if (tab.status !== 'loading' && !reload) continue;
      inFlight.current.add(tab.id);
      fs.request('read_file', { path: tab.path })
        .then((result) => dispatch({ type: reload ? 'reloaded' : 'loaded', path: tab.path, result }))
        .catch((err) => dispatch({ type: 'failed', path: tab.path, error: err.code || err.message }))
        .finally(() => inFlight.current.delete(tab.id));
    }
  }, [tabs, fs, dispatch]);

  // Keep Monaco models in step with the tabs.
  useEffect(() => {
    if (!monaco) return;
    const live = new Set();
    const setText = (model, text) => {
      if (model.getValue() === text) return;
      applying.current = true;
      model.pushEditOperations([], [{ range: model.getFullModelRange(), text }], () => null);
      applying.current = false;
    };
    const ensure = (key, text, language) => {
      live.add(key);
      let model = models.current.get(key);
      if (!model) {
        model = monaco.editor.createModel(text, language);
        models.current.set(key, model);
      } else setText(model, text);
      return model;
    };
    for (const tab of tabs.tabs) {
      if (tab.kind === 'file' && tab.status === 'ready') ensure(tab.id, tab.text, languageFor(tab.path));
      if (tab.kind === 'diff') {
        if (tab.before !== null && tab.after !== null) {
          ensure(`${tab.id}:a`, tab.before, languageFor(tab.path));
          ensure(`${tab.id}:b`, tab.after, languageFor(tab.path));
        } else ensure(tab.id, tab.diff, 'plaintext');
      }
    }
    for (const [key, model] of [...models.current]) {
      if (!live.has(key)) { model.dispose(); models.current.delete(key); }
    }
  }, [monaco, tabs]);

  // Show the active tab.
  const showsDiffEditor = activeTab?.kind === 'diff' && activeTab.before !== null && activeTab.after !== null;
  useEffect(() => {
    const editor = editorRef.current;
    const diff = diffRef.current;
    if (!editor || !diff) return;
    if (showsDiffEditor) {
      diff.setModel({ original: models.current.get(`${activeTab.id}:a`), modified: models.current.get(`${activeTab.id}:b`) });
      editor.setModel(null);
      return;
    }
    diff.setModel(null);
    const model = activeTab ? models.current.get(activeTab.id) : null;
    if (editor.getModel() !== model) editor.setModel(model || null);
    editor.updateOptions({ readOnly: !activeTab || activeTab.kind === 'diff' || activeTab.readOnly });
  }, [monaco, activeTab, showsDiffEditor, tabs]);

  function close(tab) {
    if (isDirty(tab) && !window.confirm(`Discard unsaved changes to ${tab.path}?`)) return;
    dispatch({ type: 'close', id: tab.id });
  }

  async function reloadFromDisk(tab) {
    try {
      dispatch({ type: 'reloaded', path: tab.path, result: await fs.request('read_file', { path: tab.path }) });
    } catch (err) {
      setNotice(`Couldn't reload ${tab.path}: ${err.message}`);
    }
  }

  const showsEditor = activeTab && (activeTab.kind === 'diff' ? !showsDiffEditor : activeTab.status === 'ready');
  const decision = activeTab?.kind === 'diff' ? decisionFor(activeTab.approvalId) : null;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div role="tablist" aria-label="Open files" className="flex min-h-[32px] items-stretch overflow-x-auto border-b border-border bg-surface text-xs">
        {tabs.tabs.map((tab) => {
          const name = tab.path.split('/').pop();
          const active = tab.id === tabs.active;
          return (
            <div key={tab.id} className={`group flex items-center border-r border-border ${active ? 'bg-canvas' : ''}`}>
              <button type="button" role="tab" aria-selected={active} title={tab.path}
                onClick={() => dispatch({ type: 'activate', id: tab.id })}
                onDoubleClick={() => tab.kind === 'file' && dispatch({ type: 'open', path: tab.path, pin: true })}
                className={`flex items-center gap-1 px-3 py-1.5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent ${tab.preview ? 'italic' : ''}`}>
                {tab.kind === 'diff' ? (tab.git ? `${name} (${tab.staged ? 'staged' : 'changes'})` : `Review: ${name}`) : name}
                {isDirty(tab) && <Circle size={7} className="fill-current" aria-label="Unsaved changes" />}
                {tab.saving && <Loader2 size={11} className="animate-spin" aria-label="Saving" />}
              </button>
              <button type="button" aria-label={`Close ${name}`} onClick={() => close(tab)}
                className="mr-1 rounded p-0.5 text-text-muted opacity-60 hover:bg-surface hover:opacity-100 focus-visible:opacity-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">
                <X size={11} />
              </button>
            </div>
          );
        })}
      </div>

      {notice && (
        <div role="alert" className="flex items-center justify-between border-b border-border bg-red-50 px-3 py-1 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300">
          {notice}
          <button type="button" aria-label="Dismiss" onClick={() => setNotice(null)} className="ml-2"><X size={11} /></button>
        </div>
      )}
      {activeTab?.kind === 'file' && activeTab.conflict && (
        <div role="alert" className="flex items-center gap-2 border-b border-border bg-amber-50 px-3 py-1 text-xs text-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          Changed on disk since you opened it.
          <button type="button" className={`${button} border border-current`} onClick={() => reloadFromDisk(activeTab)}>Reload</button>
          <button type="button" className={`${button} border border-current`} onClick={() => save(activeTab, { force: true })}>Overwrite</button>
        </div>
      )}
      {activeTab?.kind === 'file' && activeTab.readOnlyReason && (
        <div className="border-b border-border px-3 py-1 text-xs text-text-muted">{READ_ONLY_NOTE[activeTab.readOnlyReason]}</div>
      )}
      {activeTab?.kind === 'diff' && (
        <div className="flex items-center gap-2 border-b border-border px-3 py-1 text-xs">
          <span className="font-mono">{activeTab.path}</span>
          {!showsDiffEditor && <span className="text-text-muted">(large change: showing the diff)</span>}
          <span className="ml-auto" />
          {activeTab.git ? (
            <span className="text-text-muted">{activeTab.staged ? 'Last commit → staged' : 'Staged → on disk'}</span>
          ) : decision ? (
            <span className="text-text-muted">{decision === 'accepted' ? 'Accepted' : decision === 'rejected' ? 'Rejected' : 'Expired'}</span>
          ) : (
            <>
              <span className="text-text-muted">Ctrl+Enter accepts</span>
              <button type="button" className={`${button} bg-accent text-white`} onClick={() => decideActiveDiff(true)}>
                <Check size={11} className="mr-1 inline" />Accept
              </button>
              <button type="button" className={`${button} border border-border`} onClick={() => decideActiveDiff(false)}>Reject</button>
            </>
          )}
        </div>
      )}

      <div className="relative min-h-0 flex-1">
        <div ref={editorBox} className="absolute inset-0" style={{ display: showsEditor ? 'block' : 'none' }} aria-label="Editor" />
        <div ref={diffBox} className="absolute inset-0" style={{ display: showsDiffEditor ? 'block' : 'none' }} aria-label="Review changes" />
        {!activeTab && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 text-xs text-text-muted">
            <p className="text-sm text-text-secondary">Open a file from the tree</p>
            <dl className="grid grid-cols-[auto_auto] gap-x-4 gap-y-1.5">
              {[['Find a file', 'Ctrl+P'], ['Save', 'Ctrl+S'], ['Accept the agent’s change', 'Ctrl+Enter']].map(([what, keys]) => (
                <div key={keys} className="contents"><dt className="text-right">{what}</dt><dd><kbd className="rounded bg-surface-muted px-1.5 py-0.5 font-mono">{keys}</kbd></dd></div>
              ))}
            </dl>
          </div>
        )}
        {activeTab?.kind === 'file' && activeTab.status !== 'ready' && (
          <p className="absolute inset-0 flex items-center justify-center gap-2 text-xs text-text-muted">
            {activeTab.status === 'loading' && <><Loader2 size={12} className="animate-spin" /> Opening {activeTab.path}…</>}
            {activeTab.status === 'tooBig' && 'This file is too large to open here.'}
            {activeTab.status === 'binary' && 'This file is binary, so it can’t be opened here.'}
            {activeTab.status === 'error' && `Couldn't open ${activeTab.path} (${activeTab.error}).`}
          </p>
        )}
        {!monaco && activeTab && <p className="absolute bottom-2 right-3 text-[11px] text-text-muted">Loading the editor…</p>}
      </div>
    </div>
  );
}
