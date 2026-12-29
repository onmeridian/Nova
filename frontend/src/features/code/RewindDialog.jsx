import { useEffect, useRef, useState } from 'react';
import { Loader2, RotateCcw } from 'lucide-react';
import { rewindLists, rewindSelection } from './rewind';

// "Rewind to here": puts the files the agent changed from this turn on back the
// way they were, and removes this turn and everything after it from the conversation.

function Files({ title, paths }) {
  if (!paths.length) return null;
  return (
    <div>
      <p className="font-medium text-text-primary">{title}</p>
      <ul className="mt-1 max-h-28 overflow-auto font-mono text-[11px]">{paths.map((p) => <li key={p}>{p}</li>)}</ul>
    </div>
  );
}

export default function RewindDialog({ turnText, rewind, working, onConfirm, onCancel }) {
  const [ticked, setTicked] = useState(() => new Set());
  const cancelRef = useRef(null);
  const plan = rewind?.plan || null;
  const lists = rewindLists(plan);

  useEffect(() => { cancelRef.current?.focus(); }, []);
  useEffect(() => {
    // Always closable: if the answer is lost (a dropped connection), the user is never stuck.
    // A rewind already sent still finishes on the server and updates the conversation.
    const onKey = (e) => { if (e.key === 'Escape') onCancel(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onCancel]);

  const toggle = (path) => setTicked((old) => {
    const next = new Set(old);
    if (next.has(path)) next.delete(path); else next.add(path);
    return next;
  });
  const untickedChanged = lists.changed.filter((p) => !ticked.has(p));
  const failed = rewind?.failed || [];
  const error = rewind?.error || null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div role="dialog" aria-modal="true" aria-labelledby="rewind-title"
        className="w-full max-w-md rounded-xl border border-border bg-surface p-4 text-xs text-text-secondary flex flex-col gap-3 shadow-xl">
        <h2 id="rewind-title" className="text-sm font-semibold text-text-primary flex items-center gap-2">
          <RotateCcw size={14} aria-hidden="true" /> Rewind to here
        </h2>
        <p>This removes “<span className="text-text-primary">{turnText.length > 80 ? `${turnText.slice(0, 80)}…` : turnText}</span>” and everything after it from the conversation.</p>

        {!plan && !error && <p className="flex items-center gap-1.5"><Loader2 size={12} className="animate-spin" aria-hidden="true" /> Checking the files…</p>}
        {plan && !plan.has_files && <p>The agent didn't change any files from here on, so only the conversation goes back.</p>}
        {plan && plan.has_files && (
          <>
            <Files title="Put back the way they were" paths={lists.restore} />
            <Files title="Removed (the agent created them)" paths={lists.remove} />
            {lists.changed.length > 0 && (
              <fieldset>
                <legend className="font-medium text-text-primary">Changed since the agent edited them</legend>
                <p className="mt-0.5">Ticked files go back too, losing those later changes. Unticked files stay as they are, and their undo copies are deleted.</p>
                <ul className="mt-1 max-h-28 overflow-auto">
                  {lists.changed.map((p) => (
                    <li key={p}>
                      <label className="flex items-center gap-2 font-mono text-[11px]">
                        <input type="checkbox" checked={ticked.has(p)} onChange={() => toggle(p)} /> {p}
                      </label>
                    </li>
                  ))}
                </ul>
                {untickedChanged.length > 0 && <p className="mt-1">{untickedChanged.length} unticked: kept as they are now.</p>}
              </fieldset>
            )}
            <p>Changes made by commands (installs, generated files) are not undone. Commits aren't undone.</p>
          </>
        )}

        {error && <p role="alert" className="text-red-600">{error}</p>}
        {failed.length > 0 && (
          <div role="alert" className="text-red-600">
            <p>These files couldn't be restored, so nothing was rewound. Close any program using them and try again.</p>
            <ul className="mt-1 font-mono text-[11px]">{failed.map((f) => <li key={f.path}>{f.path}: {f.message}</li>)}</ul>
          </div>
        )}

        <div className="flex justify-end gap-2">
          <button ref={cancelRef} type="button" onClick={onCancel}
            className="h-8 px-3 rounded-md border border-border hover:bg-surface-muted">Cancel</button>
          <button type="button" onClick={() => onConfirm(rewindSelection(plan, ticked))}
            disabled={!plan || working || (Boolean(error) && !failed.length)}
            className="h-8 px-3 rounded-md bg-primary text-white font-semibold flex items-center gap-1.5 disabled:opacity-50">
            {working ? <Loader2 size={12} className="animate-spin" aria-hidden="true" /> : <RotateCcw size={12} aria-hidden="true" />} Rewind
          </button>
        </div>
      </div>
    </div>
  );
}
