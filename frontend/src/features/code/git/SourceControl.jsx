import { useEffect, useRef, useState } from 'react';
import { GitBranch, GitPullRequest, Loader2, Minus, Plus, RefreshCw, Sparkles, Upload } from 'lucide-react';
import { groupStatus, isProtectedBranch } from './gitStatus';
import { prUrl } from './prUrl';

// Source control: branch, staged and changed files, commit with a generated message, push, open a PR.
const CODE_TITLE = { M: 'Modified', A: 'Added', D: 'Deleted', U: 'Untracked', R: 'Renamed', C: 'Conflict' };
const CODE_COLOUR = { M: 'text-amber-600', A: 'text-green-600', U: 'text-green-600', R: 'text-green-600', D: 'text-red-600', C: 'text-red-600' };
const iconButton = 'rounded p-1 text-text-muted hover:bg-canvas focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-40';
const button = 'h-7 px-2.5 rounded-md text-xs flex items-center justify-center gap-1.5 disabled:opacity-50';

function FileRow({ file, staged, busy, onOpen, onToggle }) {
  const slash = file.path.lastIndexOf('/');
  const name = file.path.slice(slash + 1);
  const dir = slash > 0 ? file.path.slice(0, slash) : '';
  return (
    <li className="group flex items-center gap-1.5 px-3 py-0.5 hover:bg-canvas">
      <button type="button" onClick={() => onOpen(file, staged)} title={file.origPath ? `${file.origPath} → ${file.path}` : file.path}
        className="flex min-w-0 flex-1 items-center gap-1.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-accent">
        <span className="truncate">{name}</span>
        {dir && <span className="truncate text-[10px] text-text-muted">{dir}</span>}
      </button>
      {onToggle && (
        <button type="button" disabled={busy} onClick={() => onToggle(file.origPath ? [file.path, file.origPath] : [file.path])} className={`${iconButton} opacity-0 group-hover:opacity-100 focus-visible:opacity-100`}
          aria-label={staged ? `Unstage ${file.path}` : `Stage ${file.path}`} title={staged ? 'Unstage' : 'Stage'}>
          {staged ? <Minus size={12} /> : <Plus size={12} />}
        </button>
      )}
      <span className={`w-3 shrink-0 text-center font-mono text-[10px] font-semibold ${CODE_COLOUR[file.code] || ''}`} title={CODE_TITLE[file.code]}>{file.code}</span>
    </li>
  );
}

function Group({ title, files, staged, busy, onOpen, onToggle, allLabel, all }) {
  if (!files.length) return null;
  return (
    <section className="py-1">
      <div className="flex items-center justify-between px-3 py-0.5">
        <h3 className="text-[11px] font-semibold uppercase tracking-wide text-text-muted">{title} <span className="font-normal">{files.length}</span></h3>
        {onToggle && (
          <button type="button" disabled={busy} onClick={() => onToggle(all || files.flatMap((f) => (f.origPath ? [f.path, f.origPath] : [f.path])))} className={iconButton} aria-label={allLabel} title={allLabel}>
            {staged ? <Minus size={12} /> : <Plus size={12} />}
          </button>
        )}
      </div>
      <ul className="text-xs">
        {files.map((f) => <FileRow key={`${title}:${f.path}`} file={f} staged={staged} busy={busy} onOpen={onOpen} onToggle={onToggle} />)}
      </ul>
    </section>
  );
}

export default function SourceControl({ status, remote, fs, driverConnected, onRefresh, onOpenDiff, onOpenFile, onSuggest, suggestion, onPushed, message, onMessage, onSwitched }) {
  const setMessage = onMessage; // the draft lives in the page, so switching tabs keeps it
  const mountedAt = useRef(Date.now());
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [branches, setBranches] = useState([]);
  const [generating, setGenerating] = useState(false);

  // A generated message arrives as its own event (the page has already put its text in the draft).
  useEffect(() => {
    if (!suggestion || suggestion.n < mountedAt.current) return;
    setGenerating(false);
    setError(suggestion.error || '');
  }, [suggestion]);

  const run = async (label, op, args, after) => {
    if (!fs) return null;
    setBusy(label);
    setError('');
    try {
      const data = await fs.request(op, args);
      after?.(data);
      return data;
    } catch (err) {
      setError(err.message || String(err));
      return null;
    } finally {
      setBusy('');
      onRefresh();
    }
  };

  if (!driverConnected) return <p className="px-3 py-2 text-xs text-text-muted">Connect the folder to see its changes.</p>;
  if (!status) return <p className="flex items-center gap-1 px-3 py-2 text-xs text-text-muted"><Loader2 size={12} className="animate-spin" /> Loading…</p>;
  if (!status.is_repo) {
    return (
      <div className="flex flex-col items-start gap-2 px-3 py-3 text-xs">
        <p className="text-text-secondary">This folder isn't a git repository</p>
        <button type="button" disabled={Boolean(busy)} onClick={() => run('init', 'git.init', {})} className={`${button} border border-border hover:bg-canvas`}>
          Initialize
        </button>
        {error && <p role="alert" className="text-red-600 whitespace-pre-wrap">{error}</p>}
      </div>
    );
  }

  const groups = groupStatus(status);
  const { staged } = groups;
  const branch = status.branch;
  const pr = remote ? prUrl({ url: remote.url, defaultBranch: remote.default_branch, branch, upstream: status.upstream }) : null;
  const working = Boolean(busy);

  const stage = (paths) => run('stage', 'git.stage', { paths });
  const unstage = (paths) => run('unstage', 'git.unstage', { paths });
  const commit = () => run('commit', 'git.commit', { message }, () => setMessage(''));
  const generate = () => { setGenerating(true); setError(''); onSuggest(); };
  const loadBranches = () => fs?.request('git.branches', {}).then((data) => setBranches(data.branches || [])).catch(() => {});
  const switchTo = (name) => { if (name && name !== branch) run('switch', 'git.switch', { branch: name }, () => onSwitched()); };
  const newBranch = () => {
    const name = window.prompt('New branch name', 'feature/');
    if (name && name.trim()) run('branch', 'git.create_branch', { name: name.trim() }, () => onSwitched());
  };
  const push = async () => {
    if (isProtectedBranch(branch) && !window.confirm(`Push straight to ${branch}? Most teams merge into ${branch} through a pull request.`)) return;
    const data = await run('push', 'git.push', {});
    if (data) {
      onPushed({ command: 'git push', output: data.output, exitCode: data.exit_code });
      if (data.exit_code !== 0) setError((data.output || 'The push failed.').trim().split('\n').slice(-6).join('\n'));
    }
  };
  const open = (file, isStaged) => (file.code === 'C' ? onOpenFile(file.path) : onOpenDiff(file.path, isStaged));

  return (
    <div className="flex h-full min-h-0 flex-col text-xs">
      <div className="flex items-center gap-1.5 border-b border-border px-3 py-1.5">
        <GitBranch size={12} className="shrink-0 text-text-muted" aria-hidden="true" />
        <select aria-label="Branch" value={branch || ''} onFocus={loadBranches} onMouseDown={loadBranches} onChange={(e) => switchTo(e.target.value)} disabled={working}
          className="min-w-0 flex-1 truncate rounded border border-border bg-canvas px-1 py-0.5 text-xs">
          {!branch && <option value="">(detached)</option>}
          {[...new Set([branch, ...branches].filter(Boolean))].map((b) => <option key={b} value={b}>{b}</option>)}
        </select>
        <button type="button" onClick={newBranch} disabled={working} className={iconButton} aria-label="New branch" title="New branch"><Plus size={12} /></button>
        <button type="button" onClick={onRefresh} className={iconButton} aria-label="Refresh changes" title="Refresh changes"><RefreshCw size={12} /></button>
      </div>
      {(status.ahead > 0 || status.behind > 0 || status.state !== 'normal') && (
        <p className="border-b border-border px-3 py-1 text-[11px] text-text-muted">
          {status.state === 'merging' && 'Merging. Resolve the conflicts, then commit. '}
          {status.state === 'rebasing' && 'Rebasing. Finish it in the terminal. '}
          {status.state === 'detached' && 'Not on a branch. Create one to commit. '}
          {status.ahead > 0 && `${status.ahead} to push `}
          {status.behind > 0 && `${status.behind} to pull`}
        </p>
      )}

      <div className="flex flex-col gap-1.5 border-b border-border p-2">
        <textarea value={message} onChange={(e) => setMessage(e.target.value)} rows={3} aria-label="Commit message"
          placeholder="Commit message" className="w-full resize-y rounded-md border border-border bg-canvas px-2 py-1 text-xs" />
        <div className="flex flex-wrap gap-1.5">
          <button type="button" onClick={commit} disabled={working || !message.trim() || staged.length === 0}
            className={`${button} flex-1 bg-primary font-semibold text-white`}>
            {busy === 'commit' ? <Loader2 size={12} className="animate-spin" /> : null} Commit
          </button>
          <button type="button" onClick={generate} disabled={working || generating || staged.length === 0} title="Write a message from the staged changes"
            className={`${button} border border-border hover:bg-canvas`}>
            {generating ? <Loader2 size={12} className="animate-spin" /> : <Sparkles size={12} />} Generate message
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <button type="button" onClick={push} disabled={working || !branch} className={`${button} border border-border hover:bg-canvas`}>
            {busy === 'push' ? <Loader2 size={12} className="animate-spin" /> : <Upload size={12} />} Push
          </button>
          {pr?.href && (
            <a href={pr.href} target="_blank" rel="noopener noreferrer" className={`${button} border border-border hover:bg-canvas`}>
              <GitPullRequest size={12} /> Create pull request
            </a>
          )}
          {pr?.reason && <span className="text-[11px] text-text-muted">{pr.reason}</span>}
        </div>
        {error && <p role="alert" className="whitespace-pre-wrap text-red-600">{error}</p>}
      </div>

      <div className="min-h-0 flex-1 overflow-auto">
        <Group title="Conflicts" files={groups.conflicts} staged={false} busy={working} onOpen={open} onToggle={stage} allLabel="Mark all resolved" />
        <Group title="Staged" files={staged} staged busy={working} onOpen={open} onToggle={unstage} allLabel="Unstage all" all={['.']} />
        <Group title="Changes" files={groups.changes} staged={false} busy={working} onOpen={open} onToggle={stage} allLabel="Stage all" all={['.']} />
        {!status.entries.length && <p className="px-3 py-2 text-text-muted">No changes.</p>}
        {status.truncated > 0 && <p className="px-3 py-1 text-text-muted">…and {status.truncated} more files. Use the terminal for the full list.</p>}
      </div>
    </div>
  );
}
