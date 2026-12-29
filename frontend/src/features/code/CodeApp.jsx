import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, FolderOpen, Play, Square } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { useTheme } from '../../theme';
import ThemeToggle from '../../components/ThemeToggle';
import ChatsLink from '../../components/ChatsLink';
import { BACK_KEY, backTarget } from './backTarget.js';
import { createSessionClient } from './state/sessionClient';
import { attachSession, changeSessionModel, getSession, listModels, listSessions, startSession, uploadImage } from './codeApi';
import { ModelMenu } from './agent/pickers';
import ConnectorMenu from './connectors/ConnectorMenu';
import { listSkills } from '../skills/api';
import { loadSkills } from '../skills/load';
import { agentCommands as commandsOf, initialTimeline, reduceTimeline } from './state/timeline';
import { createFsClient } from './state/fsClient';
import { initialTree, knownFiles, reduceTree } from './explorer/tree';
import { initialTabs, isDirty, reduceTabs, tabsToRecheck } from './editor/tabs';
import AgentPanel from './AgentPanel';
import RewindDialog from './RewindDialog';
import ConnectFolder from './ConnectFolder';
import IdeLayout from './layout/IdeLayout';
import FileTree from './explorer/FileTree';
import EditorArea from './editor/EditorArea';
import QuickOpen from './editor/QuickOpen';
import TerminalPane from './terminal/TerminalPane';
import SourceControl from './git/SourceControl';
import NovaNotes from './nova/NovaNotes';
import { treeMarks } from './git/gitStatus';
import SessionList from './agent/SessionList';
import NewAgent from './agent/NewAgent';
import AgentLayout from './agent/AgentLayout';
import { panelForKey } from './agent/shortcuts.js';
import BrowserPanel from './agent/browser/BrowserPanel';
import SideChat from './agent/SideChat';
import Menu from './agent/Menu';
import { foldersOf, keepOpened, rowTitle, timeAgo } from './agent/sessions.js';
import { readView, saveView } from './agent/view.js';

// Nova Code: file tree, editor, terminal and the coding agent, all working in
// the folder connected through the dev driver. The page's own reads, saves and
// commands go straight to the driver (fsClient); the agent's go through Accept.

const STATUS_LABEL = {
  idle: 'No session',
  connecting: 'Connecting…',
  open: 'Connected',
  reconnecting: 'Reconnecting…',
  unavailable: 'Live sessions are unavailable right now',
  closed: 'Disconnected',
};

const RESET = { type: '__reset__' };
const timelineReducer = (state, action) => (action === RESET ? initialTimeline : reduceTimeline(state, action));

function StatusDot({ status }) {
  const tone = status === 'open' ? 'bg-emerald-500' : status === 'closed' ? 'bg-red-500' : status === 'idle' ? 'bg-text-muted' : 'bg-amber-500';
  return <span aria-hidden="true" className={`inline-block w-2 h-2 rounded-full ${tone}`} />;
}

// What a new agent was asked, until its window has a connected folder to send it to.
const firstMessages = new Map();

// Panels the agent window offers.
const READY_PANELS = ['changes', 'browser', 'files', 'terminal', 'side'];

const Empty = ({ children }) => <p className="p-3 text-xs text-text-muted">{children}</p>;

// One session's window. It stays mounted while other sessions are shown, so its
// chat, terminal, tabs and draft are still there on the way back.
function SessionWindow({ sessionId, active, view, onView, onRunning, onClosed, onUnsaved }) {
  const { isAuthenticated } = useAuth();
  const { theme } = useTheme();
  const navigate = useNavigate();
  const [workspace, setWorkspace] = useState('');
  const [mode, setMode] = useState('act');
  const [models, setModels] = useState([]);
  const [model, setModel] = useState('');
  const [status, setStatus] = useState('idle');
  const [session, setSession] = useState(null);
  const [timeline, dispatch] = useReducer(timelineReducer, initialTimeline);
  const [error, setError] = useState('');
  const [starting, setStarting] = useState(false);
  const [tree, treeDispatch] = useReducer(reduceTree, initialTree);
  const [tabs, tabsDispatch] = useReducer(reduceTabs, initialTabs);
  const [fs, setFs] = useState(null);
  const [terminalOpen, setTerminalOpen] = useState(true);
  const [quickOpen, setQuickOpen] = useState(false);
  const [quickFiles, setQuickFiles] = useState([]);
  const [driverEpoch, setDriverEpoch] = useState(0);
  const [rewindTurn, setRewindTurn] = useState(null);
  const [rewinding, setRewinding] = useState(false);
  const [recent, setRecent] = useState([]);
  const [useFolder, setUseFolder] = useState(null); // a connected session to share; '' for a different folder
  const [skills, setSkills] = useState([]); // for the / menu
  const [leftTab, setLeftTab] = useState('files');
  const [gitStatus, setGitStatus] = useState(null);
  const [gitRemote, setGitRemote] = useState(null);
  const [suggestion, setSuggestion] = useState(null);
  const [commitMessage, setCommitMessage] = useState('');
  const [gitBlocks, setGitBlocks] = useState([]);
  const refreshGitRef = useRef(null);
  const clientRef = useRef(null);
  const rootRef = useRef(null);
  const composer = useRef(undefined); // what's typed but not sent
  if (composer.current === undefined) {
    const first = firstMessages.get(sessionId);
    composer.current = first ? { permission: first.permission } : {};
  }
  const [panel, setPanel] = useState(null); // this session's open side panel
  const tabsRef = useRef(tabs);
  tabsRef.current = tabs;

  useEffect(() => {
    if (!isAuthenticated || !sessionId) return undefined;
    let cancelled = false;
    dispatch(RESET);
    treeDispatch({ type: 'reset' });
    tabsDispatch({ type: 'reset' });
    setQuickFiles([]);
    setError('');
    setGitStatus(null);
    setGitRemote(null);
    setCommitMessage('');
    let client = null;
    const files = createFsClient({ send: (type, payload) => client?.send(type, payload) });
    setFs(files);
    getSession(sessionId)
      .then((info) => { if (!cancelled) setSession(info); })
      .catch((err) => {
        if (cancelled) return;
        if (err.status === 404 || err.status === 401) {
          // The session is gone (for example after a server restart) or not ours: stop retrying.
          client?.close();
          setError('This session is no longer available. Start a new one.');
        } else {
          setError(err.message);
        }
      });
    client = createSessionClient({
      sessionId,
      onReset: () => { if (!cancelled) dispatch({ type: 'timeline.reset' }); },
      onStatus: (next) => {
        if (cancelled) return;
        setStatus(next);
        if (next === 'closed') files.failAll('closed');
      },
      onEvent: (env) => {
        if (cancelled) return;
        if (files.handle(env)) return; // answers to the page's own requests
        if (env.type === 'fs.event') {
          const paths = env.payload?.paths || [];
          treeDispatch({ type: 'invalidate', paths });
          tabsDispatch({ type: 'fsChanged', paths });
          refreshGitRef.current?.();
        }
        if (env.type === 'code.commit.suggestion') {
          if (env.payload?.text) setCommitMessage(env.payload.text);
          setSuggestion({ ...env.payload, n: Date.now() });
          return;
        }
        const driverNow = env.type === 'welcome' ? env.payload?.state?.driver_connected
          : env.type === 'session.state' ? env.payload?.driver_connected : undefined;
        if (driverNow === false) files.failAll('driver_disconnected');
        if (driverNow === true) setDriverEpoch((n) => n + 1);
        dispatch(env);
      },
    });
    clientRef.current = client;
    client.connect();
    return () => {
      cancelled = true;
      files.failAll('closed');
      client.close();
      clientRef.current = null;
      setFs(null);
    };
  }, [isAuthenticated, sessionId]);

  const driverConnected = timeline.driver ?? Boolean(session?.driver_connected);

  // The start page lists the last week's sessions to pick up again.
  useEffect(() => {
    if (!isAuthenticated || sessionId || !active) return undefined;
    let cancelled = false;
    listSessions().then((rows) => { if (!cancelled) setRecent(rows); }).catch(() => {});
    return () => { cancelled = true; };
  }, [isAuthenticated, sessionId, active]);

  useEffect(() => {
    if (!isAuthenticated) return undefined;
    let cancelled = false;
    listModels().then((found) => {
      if (cancelled) return;
      setModels(found.models);
      setModel((current) => current || found.default || found.models[0]?.id || '');
    }).catch(() => {}); // no list: the server's default model is used
    return () => { cancelled = true; };
  }, [isAuthenticated]);

  const onModelChange = async (id) => {
    setError('');
    try {
      const changed = await changeSessionModel(sessionId, id);
      setSession((current) => (current ? { ...current, ...changed } : current));
    } catch (err) {
      setError(err.message);
    }
  };

  // A rewind answer: close on success, stay open to show what failed.
  const rewindResult = timeline.rewind;
  useEffect(() => {
    if (!rewindTurn || !rewindResult) return;
    if (rewindResult.done?.turn_id === rewindTurn.turnId) { setRewindTurn(null); setRewinding(false); }
    else if (rewindResult.error || rewindResult.failed?.length) setRewinding(false);
  }, [rewindResult, rewindTurn]);

  // A (re)connected folder: reload the tree and gather paths for quick open.
  useEffect(() => {
    if (!driverConnected || !fs) return;
    treeDispatch({ type: 'refreshAll' });
    fs.request('list_dir', { path: '.', depth: 4 })
      .then((data) => setQuickFiles((data.entries || []).filter((e) => e.type === 'file').map((e) => e.path)))
      .catch(() => {});
  }, [driverConnected, fs, driverEpoch]);

  // After any command, re-read clean open files and reload those that changed.
  const recheckTabs = useCallback(() => {
    if (!fs) return;
    for (const path of tabsToRecheck(tabsRef.current)) {
      const tab = tabsRef.current.tabs.find((t) => t.kind === 'file' && t.path === path);
      fs.request('read_file', { path })
        .then((result) => { if (result.sha256 !== tab?.sha256) tabsDispatch({ type: 'reloaded', path, result }); })
        .catch(() => {});
    }
  }, [fs]);

  const agentCommands = useMemo(() => commandsOf(timeline), [timeline]);
  useEffect(() => { if (agentCommands.length) recheckTabs(); }, [agentCommands.length, recheckTabs]);

  // Git status for the Source control tab and the tree colours. Re-read after anything that can change it.
  const refreshGit = useCallback(() => {
    if (!fs || !driverConnected) return;
    fs.request('git.status', {})
      .then((data) => {
        setGitStatus(data);
        if (data.is_repo) fs.request('git.remote', {}).then(setGitRemote).catch(() => setGitRemote(null));
        else setGitRemote(null);
      })
      .catch(() => {});
  }, [fs, driverConnected]);
  refreshGitRef.current = refreshGit;
  // What the / menu offers; looked up again after a run, which may have added a skill.
  useEffect(() => {
    if (!sessionId || timeline.running) return undefined;
    let cancelled = false;
    loadSkills({ driver: driverConnected ? fs : null, saved: listSkills }).then((found) => { if (!cancelled) setSkills(found); });
    return () => { cancelled = true; };
  }, [sessionId, fs, driverConnected, driverEpoch, timeline.running]);
  useEffect(() => { refreshGit(); }, [refreshGit, driverEpoch, agentCommands.length, timeline.running]);
  const [runsDone, setRunsDone] = useState(0); // the Nova notes tab reloads after every run
  const unsaved = tabs.tabs.some(isDirty);
  useEffect(() => { if (sessionId) onUnsaved(sessionId, unsaved || Boolean(composer.current.text)); }, [sessionId, unsaved, active, onUnsaved]);
  useEffect(() => () => { if (sessionId) onRunning(sessionId, undefined); }, [sessionId, onRunning]); // the server's word again
  useEffect(() => { if (sessionId) onRunning(sessionId, timeline.running); }, [sessionId, timeline.running, onRunning]);
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !timeline.running) setRunsDone((n) => n + 1);
    wasRunning.current = timeline.running;
  }, [timeline.running]);
  useEffect(() => {
    if (!sessionId || !active) return undefined;
    refreshGitRef.current?.(); // another session may have changed the folder
    const onFocus = () => refreshGitRef.current?.();
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [sessionId, active]);
  const marks = useMemo(() => treeMarks(gitStatus), [gitStatus]);
  // Open the terminal when the agent starts a command, unless another panel is in use
  const commandRunning = agentCommands.some((c) => c.status === 'running');
  useEffect(() => {
    if (commandRunning) setPanel((current) => current ?? 'terminal');
  }, [commandRunning]);
  const terminalBlocks = useMemo(() => [...agentCommands, ...gitBlocks], [agentCommands, gitBlocks]);
  const openGitDiff = (path, staged) => {
    fs?.request('git.file_versions', { path, staged })
      .then((v) => tabsDispatch({ type: 'openGitDiff', path, staged, before: v.before, after: v.after }))
      .catch((err) => setError(err.message));
  };
  const onPushed = (block) => setGitBlocks((list) => [...list, { ...block, label: 'you', callId: `push-${Date.now()}`, status: block.exitCode === 0 ? 'done' : 'failed' }]);

  useEffect(() => {
    if (!sessionId || !active || view !== 'ide') return undefined;
    const onKey = (event) => {
      if (!(event.ctrlKey || event.metaKey)) return;
      if (event.key === '`') { event.preventDefault(); setTerminalOpen((open) => !open); }
      else if (event.key.toLowerCase() === 'p' && !event.shiftKey && !event.defaultPrevented) { event.preventDefault(); setQuickOpen(true); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [sessionId, active, view]);

  useEffect(() => {
    if (!sessionId || !active || view !== 'agent') return undefined;
    const onKey = (event) => {
      const id = panelForKey(event);
      if (!id || !READY_PANELS.includes(id)) return;
      event.preventDefault();
      event.stopPropagation();
      setPanel((current) => (current === id ? null : id));
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [sessionId, active, view]);

  // Send what the new agent was asked, once its folder is there.
  useEffect(() => {
    const first = firstMessages.get(sessionId);
    if (!first || status !== 'open') return;
    if (!driverConnected) { // waiting for a folder: keep it visible in the message box
      if (composer.current.text === undefined || composer.current.text === '') composer.current.text = first.text;
      return;
    }
    firstMessages.delete(sessionId);
    if (!first.text) return;
    composer.current.text = '';
    clientRef.current?.send('user.message', {
      text: first.text, mode: first.permission === 'plan' ? 'plan' : 'act',
      auto_accept: first.permission === 'edits' || first.permission === 'auto', ...(first.permission === 'auto' && { auto_run: true }),
    });
  });
  if (!isAuthenticated) return <Navigate to="/login" replace />;

  const connected = recent.filter((r) => r.driver_connected);
  const shared = connected.find((r) => r.session_id === useFolder) ?? (useFolder === '' ? undefined : connected[0]);
  const onStart = async (event) => {
    event.preventDefault();
    const name = shared ? shared.workspace : workspace.trim();
    if (!name) {
      setError('Enter a workspace name, such as the repo or folder you want to work on.');
      return;
    }
    setStarting(true);
    setError('');
    try {
      const created = await startSession(name, mode, models.length > 1 ? model : null);
      // the new session still opens if the folder has gone: it shows how to connect one
      if (shared) await attachSession(created.session_id, shared.session_id).catch(() => {});
      navigate(`/code/${created.session_id}`);
    } catch (err) {
      setError(err.status === 404 ? 'Nova Code is not turned on for this server yet.' : err.message);
    } finally {
      setStarting(false);
    }
  };

  const onEnd = () => {
    clientRef.current?.close();
    setSession(null);
    setStatus('idle');
    onClosed(sessionId);
    navigate('/code');
  };

  const shownStatus = sessionId ? status : 'idle';
  const startAgent = async ({ text, permission, folderId, name }) => {
    const folder = connected.find((s) => s.session_id === folderId);
    setStarting(true);
    setError('');
    try {
      const created = await startSession(folder?.workspace || name || 'project', permission === 'plan' ? 'plan' : 'act', models.length > 1 ? model : null);
      // the new session still opens if the folder has gone: it shows how to connect one
      if (folder) await attachSession(created.session_id, folder.session_id).catch(() => {});
      firstMessages.set(created.session_id, { text, permission });
      navigate(`/code/${created.session_id}`);
    } catch (err) {
      setError(err.status === 404 ? 'Nova Code is not turned on for this server yet.' : err.message);
    } finally {
      setStarting(false);
    }
  };
  const sendMessage = (text, runMode, autoAccept, attached = {}) => clientRef.current?.send('user.message', { text, mode: runMode, auto_accept: autoAccept, ...attached });
  const onCommand = async (name) => {
    setError('');
    if (name === 'model') { rootRef.current?.querySelector('[data-model-picker]')?.focus(); return; }
    if (name === 'compact') { clientRef.current?.send('user.message', { text: '/compact', compact: true }); return; }
    if (name === 'clear' && session) {
      try {
        const current = models.some((m) => m.id === session.model) ? session.model : null;
        const created = await startSession(session.workspace, session.mode, current);
        if (driverConnected) await attachSession(created.session_id, sessionId).catch(() => {});
        navigate(`/code/${created.session_id}`);
      } catch (err) {
        setError(err.message);
      }
    }
  };
  // Unknown until the lists arrive: then the server decides.
  const sessionModel = models.find((m) => m.id === session?.model);
  const canAttachImages = sessionModel ? Boolean(sessionModel.supports_images) : true;
  const picker = session && models.length > 0
    ? <ModelMenu models={models} value={sessionModel ? session.model : ''} onChange={onModelChange} />
    : session?.model_label ? <span className="text-xs text-text-muted truncate" title="The model this session uses">{session.model_label}</span> : null;
  const decide = (approvalId, approved) => clientRef.current?.send('approval.decision', { approval_id: approvalId, approved });
  const stop = () => clientRef.current?.send('run.cancel', {});
  const openRewind = (item) => {
    dispatch({ type: 'rewind.clear' });
    setRewinding(false);
    setRewindTurn(item);
    clientRef.current?.send('code.rewind.plan', { turn_id: item.turnId });
  };
  const confirmRewind = (includeChanged) => {
    dispatch({ type: 'rewind.clear' });
    dispatch({ type: 'code.rewind.plan.result', payload: timeline.rewind?.plan || {} });
    setRewinding(true);
    clientRef.current?.send('code.rewind', { turn_id: rewindTurn.turnId, include_changed: includeChanged });
  };
  const openFile = (path, { pin = false } = {}) => { tabsDispatch({ type: 'open', path, pin }); setQuickOpen(false); };
  const decisionFor = (approvalId) => timeline.items.find((i) => i.kind === 'approval' && i.approvalId === approvalId)?.decision ?? null;
  const review = (item) => {
    setPanel('changes');
    tabsDispatch({ type: 'openDiff', approvalId: item.approvalId, path: item.path, before: item.before, after: item.after, diff: item.diff });
  };
  const activeTab = tabs.tabs.find((t) => t.id === tabs.active);
  const sourceControl = <SourceControl status={gitStatus} remote={gitRemote} fs={fs} driverConnected={driverConnected} onRefresh={refreshGit}
                        onOpenDiff={openGitDiff} onOpenFile={(path) => openFile(path, { pin: true })}
                        onSuggest={() => clientRef.current?.send('code.commit.suggest', {})} suggestion={suggestion} onPushed={onPushed}
                        message={commitMessage} onMessage={setCommitMessage}
                        onSwitched={() => { treeDispatch({ type: 'refreshAll' }); recheckTabs(); }} />;
  const editorArea = <EditorArea fs={fs} tabs={tabs} dispatch={tabsDispatch} theme={theme} decisionFor={decisionFor} onDecide={decide} onQuickOpen={() => setQuickOpen(true)} />;
  const terminalPane = <TerminalPane fs={fs} folderName={session?.workspace} driverConnected={driverConnected} theme={theme} agentCommands={terminalBlocks} onCommandDone={() => { recheckTabs(); refreshGit(); }} />;
  const fileTree = <FileTree tree={tree} dispatch={treeDispatch} fs={fs} onOpen={openFile} driverConnected={driverConnected} activePath={activeTab?.path} marks={marks} />;
  // The editor sits under the list it was opened from, once something is open.
  const withEditor = (list) => (
    <div className="flex h-full min-h-0 flex-col">
      <div className={tabs.tabs.length ? 'h-2/5 min-h-0 border-b border-border' : 'min-h-0 flex-1'}>{list}</div>
      {tabs.tabs.length > 0 && <div className="min-h-0 flex-1">{editorArea}</div>}
    </div>
  );
  // Only the shown panel holds the editor: two Monaco copies would share one file model.
  const panels = sessionId ? {
    changes: panel === 'changes' ? withEditor(sourceControl) : sourceControl,
    files: panel === 'files' ? withEditor(fileTree) : fileTree,
    browser: <BrowserPanel />,
    terminal: terminalPane,
    side: <SideChat sessionId={sessionId} />,
  } : {};
  const chat = (
    <>
          {!sessionId && view === 'agent' ? (
            <NewAgent folders={connected} starting={starting} error={error} onStart={startAgent}
              modelPicker={models.length > 0 ? <ModelMenu models={models} value={model} onChange={setModel} up={false} /> : null} />
          ) : !sessionId ? (
            <form onSubmit={onStart} className={`flex flex-col gap-3 ${view === 'agent' ? 'mx-auto w-full max-w-md px-4 pt-16' : 'p-4'}`}>
              <h2 className={view === 'agent' ? 'text-center text-base font-semibold' : 'text-sm font-semibold'}>Start a session</h2>
              {connected.length > 0 && (
                <div className="flex flex-col gap-1 text-xs text-text-secondary">
                  Folder
                  <Menu value={shared?.session_id ?? ''} onChange={setUseFolder} label="Folder" icon={FolderOpen} up={false}
                    options={[...foldersOf(connected).map((f) => ({ value: f.session_id, label: f.workspace, hint: 'Connected' })), { value: '', label: 'Another folder…' }]} />
                </div>
              )}
              {!shared && <label className="flex flex-col gap-1 text-xs text-text-secondary">
                Workspace
                <input
                  value={workspace}
                  onChange={(e) => setWorkspace(e.target.value)}
                  maxLength={300}
                  placeholder="e.g. billing-service"
                  className="h-9 px-3 rounded-lg border border-border bg-canvas text-sm text-text-primary"
                />
              </label>}
              <fieldset className="flex gap-2 text-xs">
                <legend className="sr-only">Mode</legend>
                {['act', 'plan'].map((m) => (
                  <label key={m} className={`flex-1 h-9 rounded-lg border flex items-center justify-center cursor-pointer ${mode === m ? 'border-text-primary text-text-primary' : 'border-border text-text-secondary'}`}>
                    <input type="radio" name="mode" value={m} checked={mode === m} onChange={() => setMode(m)} className="sr-only" />
                    {m === 'act' ? 'Act' : 'Plan first'}
                  </label>
                ))}
              </fieldset>
              {models.length > 1 && (
                <label className="flex flex-col gap-1 text-xs text-text-secondary">
                  Model
                  <ModelMenu models={models} value={model} onChange={setModel} />
                </label>
              )}
              <button type="submit" disabled={starting} className="h-9 rounded-lg bg-primary text-white text-sm font-semibold flex items-center justify-center gap-2 disabled:opacity-60">
                <Play size={14} aria-hidden="true" />
                {starting ? 'Starting…' : 'Start session'}
              </button>
              {error && <p role="alert" className="text-xs text-red-600">{error}</p>}
              {view === 'ide' && recent.length > 0 && (
                <section aria-labelledby="recent-title" className="pt-2 flex flex-col gap-1.5">
                  <h2 id="recent-title" className="text-xs font-semibold text-text-secondary">Recent sessions</h2>
                  <ul className="flex flex-col gap-1">
                    {recent.map((r) => (
                      <li key={r.session_id}>
                        <Link to={`/code/${r.session_id}`} className="block rounded-lg px-3 py-1.5 text-xs hover:bg-surface-muted">
                          <span className="block truncate font-medium text-text-primary">{rowTitle(r)}</span>
                          <span className="block truncate text-[11px] text-text-muted">{r.workspace} · {timeAgo(r.last_active)}</span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </form>
          ) : (
            <>
              {error && <p role="alert" className="px-4 pt-3 text-xs text-red-600">{error}</p>}
              {!driverConnected && <ConnectFolder sessionId={sessionId} />}
              <AgentPanel
                key={sessionId}
                memory={composer.current}
                skills={skills}
                modelPicker={<><ConnectorMenu key={sessionId} sessionId={sessionId} running={timeline.running} />{picker}</>}
                reasoning={Boolean(sessionModel?.reasoning)}
                files={[...new Set([...knownFiles(tree), ...quickFiles])]}
                canAttachImages={canAttachImages}
                onUpload={(file) => uploadImage(sessionId, file)}
                onCommand={onCommand}
                items={timeline.items}
                running={timeline.running}
                defaultMode={session?.mode || 'act'}
                draft={timeline.draft}
                onRewind={openRewind}
                onSend={sendMessage}
                onStop={stop}
                onDecide={decide}
                onReview={review}
              />
            </>
          )}
    </>
  );

  return (
    <div ref={rootRef} className="h-full flex flex-col bg-canvas text-text-primary">
      <header className="h-11 shrink-0 flex items-center gap-3 px-3 border-b border-border bg-surface">
        <ChatsLink to={backTarget(sessionStorage.getItem(BACK_KEY))} aria-label="Back to Nova" title="Back to Nova"
          className="flex shrink-0 items-center rounded-md p-1 text-text-secondary hover:bg-surface-muted hover:text-text-primary focus-visible:outline-2 focus-visible:outline-accent">
          <ArrowLeft size={16} aria-hidden="true" />
        </ChatsLink>
        <h1 className="shrink-0 text-sm font-semibold">{view === 'agent' && !sessionId ? 'New' : 'Code'}</h1>
        {session && <span className="rounded-full bg-surface-muted px-2 py-0.5 text-xs text-text-secondary truncate" title="The connected folder">{session.workspace}</span>}
        {session && !models.length && session.model_label && <span className="text-xs text-text-muted truncate" title="The model this session uses">· {session.model_label}</span>}
        {sessionId && error && <span role="alert" className="truncate text-xs text-red-600">{error}</span>}
        <span className="ml-auto flex items-center gap-2 text-xs text-text-secondary" role="status" aria-live="polite">
          <StatusDot status={shownStatus} />
          {session && shownStatus === 'open' && !driverConnected ? 'No folder' : STATUS_LABEL[shownStatus]}
        </span>
        <button type="button" onClick={() => onView(view === 'agent' ? 'ide' : 'agent')}
          className="h-8 shrink-0 rounded-lg border border-border px-3 text-xs hover:bg-surface-muted">
          {view === 'agent' ? 'Open in IDE' : 'Agent window'}
        </button>
        <ThemeToggle />
        {sessionId && (
          <button type="button" onClick={onEnd} title="End this session" className="h-8 shrink-0 rounded-lg px-2 text-xs flex items-center gap-1.5 text-text-secondary hover:bg-surface-muted">
            <Square size={12} aria-hidden="true" /> End
          </button>
        )}
      </header>

      <div className="flex-1 min-h-0">
        {view === 'agent' ? (
          <AgentLayout chat={chat} panels={panels} panel={panel} onPanel={setPanel} />
        ) : (
        <IdeLayout
          terminalOpen={terminalOpen}
          explorer={sessionId
            ? (
              <div className="flex h-full min-h-0 flex-col">
                <div role="tablist" aria-label="Explorer views" className="flex shrink-0 border-b border-border text-[11px]">
                  {[['files', 'Files'], ['git', 'Source control'], ['nova', 'Nova notes']].map(([id, label]) => (
                    <button key={id} type="button" role="tab" aria-selected={leftTab === id} onClick={() => setLeftTab(id)}
                      className={`flex-1 px-2 py-1.5 ${leftTab === id ? 'border-b-2 border-accent font-semibold text-text-primary' : 'text-text-muted hover:text-text-primary'}`}>
                      {label}{id === 'git' && gitStatus?.entries?.length ? ` (${gitStatus.entries.length})` : ''}
                    </button>
                  ))}
                </div>
                <div className="min-h-0 flex-1">
                  {leftTab === 'nova' && <NovaNotes fs={fs} driverConnected={driverConnected} refreshKey={runsDone} />}
                  {leftTab === 'files'
                    ? <FileTree tree={tree} dispatch={treeDispatch} fs={fs} onOpen={openFile} driverConnected={driverConnected} activePath={activeTab?.path} marks={marks} />
                    : leftTab === 'git' && sourceControl}
                </div>
              </div>
            )
            : <Empty>Start a session to see your folder.</Empty>}
          editor={sessionId
            ? editorArea
            : <Empty>Files you open will appear here.</Empty>}
          terminal={sessionId
            ? terminalPane
            : <Empty>Commands run here once a folder is connected.</Empty>}
          agent={chat}
        />
        )}
      </div>
      {rewindTurn && (
        <RewindDialog turnText={rewindTurn.text} rewind={timeline.rewind} working={rewinding}
          onConfirm={confirmRewind} onCancel={() => { setRewindTurn(null); setRewinding(false); }} />
      )}
      {quickOpen && (
        <QuickOpen files={[...new Set([...knownFiles(tree), ...quickFiles])]} onPick={(path) => openFile(path, { pin: true })} onClose={() => setQuickOpen(false)} />
      )}
    </div>
  );
}

// Which sessions have a window, and the list beside them.
export default function CodeApp() {
  const { isAuthenticated } = useAuth();
  const { sessionId = '' } = useParams();
  const navigate = useNavigate();
  const [view, setView] = useState(() => readView());
  const [opened, setOpened] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [running, setRunning] = useState({});

  const [ended, setEnded] = useState('');
  const unsaved = useRef(new Set());
  // Ending navigates in a transition: until the address changes, don't reopen the ended session.
  const open = keepOpened(opened, sessionId === ended ? '' : sessionId, unsaved.current);
  if (open !== opened) setOpened(open);
  if (ended && sessionId !== ended) setEnded('');
  const onUnsaved = useCallback((id, value) => { unsaved.current[value ? 'add' : 'delete'](id); }, []);

  const onView = (next) => { saveView(next); setView(next); };
  const onRunning = useCallback((id, value) => setRunning((map) => (map[id] === value ? map : { ...map, [id]: value })), []);
  const onClosed = useCallback((id) => {
    setEnded(id);
    unsaved.current.delete(id);
    setOpened((list) => list.filter((other) => other !== id));
  }, []);

  const onRenamed = useCallback((id, title) => setSessions((rows) => rows.map((s) => (s.session_id === id ? { ...s, title } : s))), []);
  const onRemoved = (id) => {
    setSessions((rows) => rows.filter((s) => s.session_id !== id));
    onClosed(id);
    if (id === sessionId) navigate('/code');
  };

  useEffect(() => {
    if (!isAuthenticated || view !== 'agent') return undefined;
    let cancelled = false;
    const load = () => listSessions().then((rows) => { if (!cancelled) setSessions(rows); }).catch(() => {});
    load();
    const timer = setInterval(load, 10000);
    return () => { cancelled = true; clearInterval(timer); };
  }, [isAuthenticated, sessionId, view, running]);

  if (!isAuthenticated) return <Navigate to="/login" replace />;

  return (
    <div className={"flex h-full min-h-0 bg-surface"}>
      {view === 'agent' && <SessionList sessions={sessions} currentId={sessionId} running={running} onRenamed={onRenamed} onRemoved={onRemoved} />}
      <div className="h-full min-w-0 flex-1 overflow-hidden">
        {[...[...open].sort(), ...(sessionId ? [] : [''])].map((id) => (
          <div key={id || 'new'} className="h-full" hidden={id !== sessionId}>
            <SessionWindow key={id || 'new'} sessionId={id} active={id === sessionId} view={view} onView={onView}
              onRunning={onRunning} onClosed={onClosed} onUnsaved={onUnsaved} />
          </div>
        ))}
      </div>
    </div>
  );
}
