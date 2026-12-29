import { useCallback, useEffect, useState } from 'react';
import { FileText, Loader2, RefreshCw } from 'lucide-react';
import { savings, totals } from './novaSavings';

// The Nova notes tab: the project scratchbook (.nova/workspace.nova), the documents Nova has
// digested with what each saves, and today's session notes.

const heading = 'px-3 pt-2 pb-1 text-[10px] font-semibold uppercase tracking-wide text-text-muted';

export default function NovaNotes({ fs, driverConnected, refreshKey }) {
  const [listing, setListing] = useState(null);
  const [draft, setDraft] = useState(null); // null until loaded; kept until Save
  const [dirty, setDirty] = useState(false);
  const [state, setState] = useState({ saving: false, note: '' });
  const [error, setError] = useState('');

  const load = useCallback(() => {
    if (!driverConnected) return;
    setError('');
    fs.request('nova.list', {}).then(setListing).catch((e) => setError(e.message || 'Could not load Nova notes.'));
    fs.request('nova.workspace_read', {})
      .then((data) => { setDirty((wasDirty) => { if (!wasDirty) setDraft(data.text || ''); return wasDirty; }); })
      .catch((e) => setError(e.message || 'Could not load the scratchbook.'));
  }, [fs, driverConnected]);

  useEffect(() => { load(); }, [load, refreshKey]);

  if (!driverConnected) return <p className="p-3 text-xs text-text-muted">Connect a folder to see its Nova notes.</p>;

  const save = () => {
    setState({ saving: true, note: '' });
    fs.request('nova.workspace_write', { text: draft ?? '' })
      .then(() => { setDirty(false); setState({ saving: false, note: 'Saved' }); load(); })
      .catch((e) => setState({ saving: false, note: e.message || 'Could not save.' }));
  };

  const digests = listing?.digests || [];
  const sum = totals(digests);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto text-xs">
      <div className="flex items-center justify-between px-3 pt-2">
        <span className="text-[11px] text-text-secondary">.nova — what Nova remembers about this folder</span>
        <button type="button" onClick={load} title="Refresh" aria-label="Refresh Nova notes"
          className="rounded p-1 text-text-muted hover:bg-canvas hover:text-text-primary"><RefreshCw size={12} /></button>
      </div>
      {error && <p role="alert" className="px-3 pt-1 text-red-600">{error}</p>}

      <h3 className={heading}>Scratchbook</h3>
      <div className="px-3">
        <textarea aria-label="Scratchbook" value={draft ?? ''} disabled={draft === null}
          onChange={(e) => { setDraft(e.target.value); setDirty(true); setState({ saving: false, note: '' }); }}
          rows={10} spellCheck={false}
          className="w-full resize-y rounded border border-border bg-canvas p-2 font-mono text-[11px] text-text-primary outline-none focus-visible:ring-2 focus-visible:ring-accent" />
        <div className="flex items-center gap-2 pt-1">
          <button type="button" onClick={save} disabled={state.saving || !dirty}
            className="rounded bg-accent px-2 py-1 text-[11px] font-medium text-white disabled:opacity-50">
            {state.saving && <Loader2 size={12} className="mr-1 inline animate-spin" aria-label="Saving" />}<span>Save</span>
          </button>
          {state.note && <span className="text-text-muted" role="status">{state.note}</span>}
        </div>
      </div>

      <h3 className={heading}>Digested files</h3>
      {digests.length === 0
        ? <p className="px-3 text-text-muted">No documents digested yet. Nova digests a document the first time it reads one.</p>
        : (
          <>
            <p className="px-3 pb-1 text-text-secondary">{sum.files} {sum.files === 1 ? 'file' : 'files'} digested · {sum.percent}% fewer tokens</p>
            <ul>
              {digests.map((d) => (
                <li key={d.sha256} className="flex items-start gap-1.5 px-3 py-0.5" title={d.sha256}>
                  <FileText size={12} className="mt-0.5 shrink-0 text-text-muted" />
                  <span className="min-w-0">
                    <span className="block truncate text-text-primary">{d.source}</span>
                    <span className="block text-[10px] text-text-muted">{savings(d).label}</span>
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}

      <h3 className={heading}>Session notes (today)</h3>
      {listing?.session_notes?.length
        ? <ul className="px-3 pb-3">{listing.session_notes.map((line, i) => <li key={i} className="py-0.5 text-text-secondary">{line}</li>)}</ul>
        : <p className="px-3 pb-3 text-text-muted">Nothing yet today.</p>}
    </div>
  );
}
