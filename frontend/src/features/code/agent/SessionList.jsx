import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Blocks, FolderKanban, Library, MoreHorizontal, PanelLeftClose, PanelLeftOpen, Pencil, Plus, Search, Trash2 } from 'lucide-react';
import { removeSession, renameSession } from '../codeApi';
import { groupByDay, groupByFolder, rowTitle, timeAgo } from './sessions.js';

const COLLAPSED_KEY = 'nova_code_sidebar_collapsed';
const ROW = 'mx-2 flex h-9 items-center gap-2 rounded-lg px-2 text-sm text-text-primary hover:bg-surface-muted';

const ITEM = 'flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left hover:bg-surface-muted';

function savedCollapsed() {
  try {
    return window.localStorage.getItem(COLLAPSED_KEY) === '1';
  } catch {
    return false;
  }
}

/** The left side of the agent window: the way around Nova, and every session, each one its own agent. */
export default function SessionList({ sessions, currentId, running, onRenamed, onRemoved }) {
  const [menu, setMenu] = useState(null); // { session, x, y, confirm }
  const [editing, setEditing] = useState(null); // { id, title }
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [byFolder, setByFolder] = useState(false);
  const [collapsed, setCollapsed] = useState(savedCollapsed);
  const wanted = query.trim().toLowerCase();
  const shown = wanted ? sessions.filter((s) => `${rowTitle(s)} ${s.workspace}`.toLowerCase().includes(wanted)) : sessions;

  const collapse = (value) => {
    setCollapsed(value);
    try {
      window.localStorage.setItem(COLLAPSED_KEY, value ? '1' : '0');
    } catch {
      // private windows may refuse storage
    }
  };

  useEffect(() => {
    if (!menu) return undefined;
    const close = (event) => {
      if (event.type === 'keydown' ? event.key === 'Escape' : !event.target.closest?.('[data-session-menu]')) setMenu(null);
    };
    window.addEventListener('mousedown', close);
    window.addEventListener('keydown', close);
    return () => { window.removeEventListener('mousedown', close); window.removeEventListener('keydown', close); };
  }, [menu]);

  const openMenu = (event, session) => {
    event.preventDefault();
    setError('');
    // opened from the keyboard there is no pointer: sit under the row instead
    const at = event.clientX || event.clientY ? { x: event.clientX, y: event.clientY }
      : (({ left, bottom }) => ({ x: left, y: bottom }))(event.currentTarget.getBoundingClientRect());
    setMenu({ session, x: Math.min(at.x, window.innerWidth - 200), y: Math.min(at.y, window.innerHeight - 120), confirm: false });
  };

  const rename = async () => {
    const { id, title } = editing;
    setEditing(null);
    if (!title.trim()) return;
    try {
      onRenamed(id, (await renameSession(id, title)).title);
    } catch (err) {
      setError(err.message);
    }
  };

  const remove = async (id) => {
    setMenu(null);
    try {
      await removeSession(id);
      onRemoved(id);
    } catch (err) {
      setError(err.message);
    }
  };

  if (collapsed) {
    const icon = 'flex h-9 w-9 items-center justify-center rounded-lg text-text-secondary hover:bg-surface-muted hover:text-text-primary';
    return (
      <nav aria-label="Agent sessions" className="flex h-full w-12 shrink-0 flex-col items-center gap-1 bg-canvas py-2">
        <button type="button" onClick={() => collapse(false)} aria-label="Open the sidebar" title="Open the sidebar" className={icon}><PanelLeftOpen size={16} aria-hidden="true" /></button>
        <Link to="/code" aria-label="New" title="New" className={icon}><Plus size={16} aria-hidden="true" /></Link>
        <button type="button" onClick={() => collapse(false)} aria-label="Search" title="Search" className={icon}><Search size={16} aria-hidden="true" /></button>
        <Link to="/artifacts" aria-label="Your library" title="Your library" className={icon}><Library size={16} aria-hidden="true" /></Link>
        <Link to="/integrations" aria-label="Plugins" title="Plugins" className={icon}><Blocks size={16} aria-hidden="true" /></Link>
      </nav>
    );
  }

  const groups = byFolder ? groupByFolder(shown) : groupByDay(shown);
  return (
    <nav aria-label="Agent sessions" className="flex h-full w-60 shrink-0 flex-col bg-canvas max-md:w-44">
      <div className="flex h-11 shrink-0 items-center gap-2 px-3">
        <span className="truncate font-display text-sm font-semibold">Nova Code</span>
        <button type="button" onClick={() => collapse(true)} aria-label="Collapse the sidebar" title="Collapse the sidebar"
          className="ml-auto rounded-md p-1 text-text-muted hover:bg-surface-muted hover:text-text-primary"><PanelLeftClose size={16} aria-hidden="true" /></button>
      </div>
      <Link to="/code" className={ROW}><Plus size={16} aria-hidden="true" /> New</Link>
      <label className={ROW}>
        <Search size={16} aria-hidden="true" />
        <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search sessions" placeholder="Search"
          className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-text-primary focus:placeholder:text-text-muted" />
      </label>
      <button type="button" onClick={() => setByFolder(!byFolder)} aria-pressed={byFolder} title="Group sessions by folder"
        className={`${ROW} ${byFolder ? 'bg-surface-muted' : ''}`}><FolderKanban size={16} aria-hidden="true" /> Projects</button>
      <Link to="/artifacts" className={ROW}><Library size={16} aria-hidden="true" /> Your library</Link>
      <Link to="/integrations" className={ROW}><Blocks size={16} aria-hidden="true" /> Plugins</Link>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        {error && <p role="alert" className="p-2 text-xs text-danger">{error}</p>}
        {!shown.length && <p className="p-2 text-xs text-text-muted">{wanted ? 'No session matches.' : 'Your sessions from the last 7 days show here.'}</p>}
        {groups.map((group) => (
          <section key={group.label} aria-label={group.label}>
            <h2 className="px-2 pb-1 pt-3 text-[11px] font-semibold uppercase tracking-wide text-text-muted">{group.label}</h2>
            <ul className="flex flex-col gap-0.5">
              {group.sessions.map((s) => (
                <li key={s.session_id} className="group relative" onContextMenu={(e) => openMenu(e, s)}>
                  {editing?.id === s.session_id ? (
                    <input autoFocus value={editing.title} maxLength={80} aria-label="Session name"
                      onChange={(e) => setEditing({ id: s.session_id, title: e.target.value })}
                      onFocus={(e) => e.target.select()} onBlur={rename}
                      onKeyDown={(e) => { if (e.key === 'Enter') rename(); else if (e.key === 'Escape') setEditing(null); }}
                      className="w-full rounded-lg border border-border-focus bg-canvas px-2 py-2 text-xs text-text-primary outline-none" />
                  ) : (
                    <>
                      <Link to={`/code/${s.session_id}`} aria-current={s.session_id === currentId ? 'page' : undefined} title={rowTitle(s)}
                        className={`block rounded-lg py-1.5 pl-2 pr-8 ${s.session_id === currentId ? 'bg-surface-muted' : 'hover:bg-surface-muted group-hover:bg-surface-muted'}`}>
                        <span className="flex min-w-0 items-center gap-2">
                          <span className="min-w-0 flex-1 truncate text-xs font-medium text-text-primary">{rowTitle(s)}</span>
                          {(running[s.session_id] ?? s.running) && <span role="img" aria-label="Working" title="Working" className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-accent" />}
                        </span>
                        <span className="block truncate text-[11px] text-text-muted">{[byFolder ? '' : s.workspace, timeAgo(s.last_active)].filter(Boolean).join(' · ')}</span>
                      </Link>
                      <button type="button" data-session-menu="" onClick={(e) => openMenu(e, s)} aria-label={`Options for ${rowTitle(s)}`} title="Options"
                        className="absolute right-1 top-1/2 -translate-y-1/2 rounded-md p-1 text-text-muted opacity-0 hover:text-text-primary focus:opacity-100 group-hover:opacity-100">
                        <MoreHorizontal size={14} aria-hidden="true" />
                      </button>
                    </>
                  )}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
      {menu && (
        <div data-session-menu="" role="menu" style={{ left: menu.x, top: menu.y }}
          className="fixed z-50 w-48 rounded-xl border border-border bg-surface p-1 text-xs shadow-xl">
          {menu.confirm ? (
            <>
              <p className="px-2 py-1.5 text-text-secondary">Delete this session and its messages for good?</p>
              <button type="button" role="menuitem" onClick={() => remove(menu.session.session_id)} className={`${ITEM} text-danger`}><Trash2 size={14} aria-hidden="true" /> Delete</button>
              <button type="button" role="menuitem" onClick={() => setMenu(null)} className={ITEM}>Cancel</button>
            </>
          ) : (
            <>
              <button type="button" role="menuitem" onClick={() => { setEditing({ id: menu.session.session_id, title: rowTitle(menu.session) }); setMenu(null); }} className={ITEM}>
                <Pencil size={14} aria-hidden="true" /> Rename
              </button>
              <button type="button" role="menuitem" onClick={() => setMenu({ ...menu, confirm: true })} className={`${ITEM} text-danger`}>
                <Trash2 size={14} aria-hidden="true" /> Remove
              </button>
            </>
          )}
        </div>
      )}
    </nav>
  );
}
