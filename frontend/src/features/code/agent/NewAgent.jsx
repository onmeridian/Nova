import { useState } from 'react';
import { FolderOpen, Send } from 'lucide-react';
import Menu from './Menu';
import { PermissionMenu } from './pickers';
import { foldersOf } from './sessions.js';

/** A new agent starts like a chat: say what to do, and pick the folder on the same box. */
export default function NewAgent({ folders, modelPicker, starting, error, onStart }) {
  const [text, setText] = useState('');
  const [permission, setPermission] = useState('ask');
  const [folderId, setFolderId] = useState(null); // null: the first connected one; '': a new folder
  const [name, setName] = useState('');
  const unique = foldersOf(folders);
  const chosen = folderId ?? unique[0]?.session_id ?? '';
  const options = [
    ...unique.map((f) => ({ value: f.session_id, label: f.workspace, hint: 'Connected' })),
    { value: '', label: 'New folder…', hint: 'Connect one on the next screen' },
  ];

  const start = (event) => {
    event?.preventDefault();
    if (!starting) onStart({ text: text.trim(), permission, folderId: chosen, name: name.trim() });
  };

  return (
    <form onSubmit={start} className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center gap-5 px-4 pb-[12vh]">
      <h2 className="text-center font-display text-2xl font-semibold">What should the agent work on?</h2>
      <div className="flex flex-col gap-1 rounded-2xl border border-border bg-canvas p-2 focus-within:border-accent">
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={20000} autoFocus
          aria-label="Task" placeholder="Describe a task, such as: add a dark mode to the settings page"
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) start(e); }}
          className="w-full resize-none bg-transparent px-2 pt-1 text-sm text-text-primary outline-none" />
        <div className="flex flex-wrap items-center gap-1 text-xs">
          <Menu value={chosen} options={options} onChange={setFolderId} label="Folder" icon={FolderOpen} up={false} />
          {!chosen && (
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} aria-label="Folder name" placeholder="Folder name"
              className="h-8 w-32 rounded-full bg-surface-muted px-3 outline-none" />
          )}
          <PermissionMenu value={permission} onChange={setPermission} up={false} />
          <span className="ml-auto flex min-w-0 items-center gap-1">
            {modelPicker}
            <button type="submit" disabled={starting || (!text.trim() && Boolean(chosen))} aria-label="Start" title="Start"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary text-white disabled:opacity-50">
              <Send size={14} aria-hidden="true" />
            </button>
          </span>
        </div>
      </div>
      {!chosen && <p className="text-center text-xs text-text-muted">You connect the folder on the next screen.</p>}
      {error && <p role="alert" className="text-center text-xs text-red-600">{error}</p>}
    </form>
  );
}
