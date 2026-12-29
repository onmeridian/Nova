import { useEffect, useState } from 'react';
import { Folder, FolderOpen } from 'lucide-react';
import { getDriverCommand } from './codeApi';
import { driverExits, invoke, listen } from '../../desktop/desktop';

/** In the app, picking a folder connects it: the app starts the driver itself. */
export default function DesktopFolder({ sessionId }) {
  const [recent, setRecent] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(driverExits.get(sessionId) || '');

  useEffect(() => {
    invoke('recent_folders').then(setRecent).catch((err) => setError(String(err)));
    return listen('driver-exit', (exit) => {
      if (exit.session_id === sessionId) { setError(exit.message); setBusy(false); }
    });
  }, [sessionId]);

  // a connected driver replaces this screen, so still being here after a while means it failed
  useEffect(() => {
    if (!busy) return undefined;
    const timer = setTimeout(() => { setBusy(false); setError("Couldn't connect the folder. Try again."); }, 30000);
    return () => clearTimeout(timer);
  }, [busy]);

  const connect = async (pick) => {
    setError('');
    driverExits.delete(sessionId);
    try {
      const folder = await pick();
      if (!folder) return;
      setBusy(true);
      const { token } = await getDriverCommand(sessionId);
      await invoke('start_driver', { folderId: folder.id, sessionId, token });
    } catch (err) {
      setError(err.message || String(err));
      setBusy(false);
    }
  };

  return (
    <section aria-label="Connect a folder" className="mx-auto w-full max-w-md px-4 pt-10 pb-4 flex flex-col items-center gap-3 text-center text-xs">
      <span className="flex h-11 w-11 items-center justify-center rounded-full bg-surface-muted"><FolderOpen size={20} aria-hidden="true" /></span>
      <h3 className="text-base font-semibold">Open a folder</h3>
      <p className="text-text-secondary">Pick the folder on your computer the agent should work in.</p>
      <button type="button" disabled={busy} onClick={() => connect(() => invoke('choose_folder'))} className="h-9 rounded-full bg-primary px-5 text-white font-semibold disabled:opacity-60">
        {busy ? 'Connecting…' : 'Open folder'}
      </button>
      {recent.length > 0 && (
        <ul className="w-full text-left" aria-label="Recent folders">
          {recent.map((folder) => (
            <li key={folder.id}>
              <button type="button" disabled={busy} onClick={() => connect(async () => folder)} className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left hover:bg-surface-muted">
                <Folder size={14} aria-hidden="true" className="shrink-0" />
                <span className="shrink-0 font-medium">{folder.name}</span>
                <span className="truncate text-text-muted">{folder.path}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert" className="text-red-600">{error}</p>}
    </section>
  );
}
