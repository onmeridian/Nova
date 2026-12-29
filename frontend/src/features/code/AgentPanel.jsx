import { useEffect, useRef, useState } from 'react';
import { Check, CircleAlert, FileCode2, Loader2, RotateCcw, Search, Send, Square, TerminalSquare, X, FolderTree, FilePen, BookOpen, NotebookPen, Blocks, Paperclip, Plus, SquareSlash } from 'lucide-react';
import { Link } from 'react-router-dom';
import Menu from './agent/Menu';
import { EFFORTS, PermissionMenu } from './agent/pickers';
import MarkdownMessage from '../../components/MarkdownMessage';
import { turnUsageText } from './state/timeline';
import TodoList from './TodoList';
import { COMMANDS, commandMatches, INIT_PROMPT, REVIEW_PROMPT } from './composer/commands.js';
import { MAX_MENTIONS, mentionAt, mentionedFiles, rankFiles } from './composer/mentions.js';

const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/webp'];
const MAX_IMAGES = 4;
const MAX_IMAGE_BYTES = 5 * 1024 * 1024;

// The coding agent's chat: messages, tool cards, approval cards, composer.

const TOOL_LABEL = {
  list_dir: ['Listed', FolderTree],
  read_file: ['Read', FileCode2],
  search: ['Searched', Search],
  write_file: ['Wrote', FilePen],
  edit_file: ['Edited', FilePen],
  run_command: ['Ran', TerminalSquare],
  nova_read: ['Read digest', BookOpen],
  nova_search: ['Searched notes', Search],
  nova_note: ['Noted', NotebookPen],
  nova_refresh: ['Re-digested', BookOpen],
  use_skill: ['Used skill', BookOpen],
};

function toolTarget(tool, args) {
  if (tool === 'run_command') return args.command;
  if (tool === 'nova_search') return `“${args.query ?? ''}”`;
  if (tool === 'use_skill') return args.name ?? '';
  if (tool === 'nova_note') return `${args.kind}: ${args.text ?? ''}`;
  if (tool === 'search') return `“${args.pattern ?? ''}”${args.path ? ` in ${args.path}` : ''}`;
  return args.path || '.';
}

function Diff({ text }) {
  return (
    <pre className="max-h-72 overflow-auto rounded-md bg-surface-muted p-2 text-[11px] leading-4 font-mono">
      {text.split('\n').map((line, i) => {
        const tone = line.startsWith('+') && !line.startsWith('+++') ? 'text-emerald-600 dark:text-emerald-400'
          : line.startsWith('-') && !line.startsWith('---') ? 'text-red-600 dark:text-red-400'
            : line.startsWith('@@') ? 'text-text-muted' : '';
        return <div key={i} className={tone}>{line || ' '}</div>;
      })}
    </pre>
  );
}

function ToolCard({ item }) {
  const [label, Icon] = item.connector ? [item.connector, Blocks] : TOOL_LABEL[item.tool] || [item.tool, FileCode2];
  const status = item.status === 'running' ? <Loader2 size={12} className="animate-spin" aria-label="Running" />
    : item.status === 'done' ? <Check size={12} className="text-emerald-600" aria-label="Done" />
      : item.status === 'stopped' ? <span className="text-[11px] text-gray-500">Stopped</span>
        : <CircleAlert size={12} className="text-red-600" aria-label={item.status} />;
  return (
    <li className="py-0.5 text-xs">
      <div className="flex items-center gap-2">
        <Icon size={13} aria-hidden="true" className="text-text-muted shrink-0" />
        <span className="text-text-secondary shrink-0">{label}</span>
        <code className="truncate font-mono text-text-primary">{item.connector ? item.action : toolTarget(item.tool, item.args)}</code>
        <span className="ml-auto shrink-0">{status}</span>
      </div>
      {item.error && <p className="mt-1 text-red-600">{item.error.message}</p>}
      {item.auto && item.diff && (
        <details className="mt-1">
          <summary className="cursor-pointer text-text-muted">Applied without asking · show change</summary>
          <Diff text={item.diff} />
        </details>
      )}
      {item.output && (
        <pre className="mt-1.5 max-h-40 overflow-auto rounded bg-surface-muted p-1.5 text-[11px] leading-4 font-mono whitespace-pre-wrap">{item.output}</pre>
      )}
    </li>
  );
}

function ApprovalCard({ item, onDecide, onReview }) {
  const title = item.approvalKind === 'command' ? 'Run this command?'
    : item.approvalKind === 'commit' ? 'Commit these changes?'
    : item.approvalKind === 'connector' ? `Run this ${item.connector} action?`
    : item.newFile ? `Create ${item.path}?` : `Change ${item.path}?`;
  return (
    <li className="border-l-2 border-primary pl-3 text-xs flex flex-col gap-2">
      <p className="font-semibold text-text-primary">{title}</p>
      {item.approvalKind === 'command' && <pre className="rounded-md bg-surface-muted p-2 font-mono text-[11px] whitespace-pre-wrap">{item.command}</pre>}
      {item.approvalKind === 'commit' && (
        <>
          <pre className="rounded-md bg-surface-muted p-2 font-mono text-[11px] whitespace-pre-wrap">{item.message}</pre>
          <ul className="flex flex-col gap-0.5 font-mono text-[11px] text-text-secondary">
            {item.files.map((f) => <li key={f} className="truncate">{f}</li>)}
          </ul>
        </>
      )}
      {item.approvalKind === 'edit' && <Diff text={item.diff} />}
      {item.approvalKind === 'connector' && (
        <>
          <p className="font-mono text-[11px] text-text-secondary">{item.action}</p>
          <pre className="max-h-56 overflow-auto rounded-md bg-surface-muted p-2 font-mono text-[11px] whitespace-pre-wrap break-words">{JSON.stringify(item.arguments, null, 2)}</pre>
        </>
      )}
      {item.decision === null ? (
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => onDecide(item.approvalId, true)}
            className="h-8 px-3 rounded-md bg-primary text-white font-semibold flex items-center gap-1.5">
            <Check size={12} aria-hidden="true" /> Accept
          </button>
          <button type="button" onClick={() => onDecide(item.approvalId, false)}
            className="h-8 px-3 rounded-md border border-border flex items-center gap-1.5 hover:bg-surface-muted">
            <X size={12} aria-hidden="true" /> Reject
          </button>
          {item.approvalKind === 'edit' && onReview && (
            <button type="button" onClick={() => onReview(item)} title="Open the change side by side in the editor"
              className="ml-auto h-8 px-3 rounded-md border border-border flex items-center gap-1.5 hover:bg-surface-muted">
              Review
            </button>
          )}
        </div>
      ) : (
        <p className="text-text-muted">
          {item.decision === 'accepted' ? 'Accepted' : item.decision === 'rejected' ? 'Rejected' : 'No longer needed'}
        </p>
      )}
    </li>
  );
}

function UserTurn({ item, running, onRewind }) {
  const usage = turnUsageText(item);
  return (
    <li className="self-end max-w-[90%] flex flex-col items-end gap-1">
      <div className="rounded-lg bg-primary text-white px-3 py-2 text-sm whitespace-pre-wrap">{item.text}</div>
      {item.images > 0 && <p className="text-[11px] text-text-muted">{item.images} screenshot{item.images > 1 ? 's' : ''} attached</p>}
      {item.interrupted && <p className="text-[11px] text-amber-700 dark:text-amber-400">Interrupted — Rewind to undo its file changes</p>}
      {usage && <p className="text-[11px] text-text-muted tabular-nums">{usage}</p>}
      {item.turnId && onRewind && (
        <button type="button" onClick={() => onRewind(item)} disabled={running}
          title={running ? 'Stop the agent first' : 'Undo this turn and everything after it'}
          className="text-[11px] text-text-muted hover:text-text-primary flex items-center gap-1 disabled:opacity-50">
          <RotateCcw size={11} aria-hidden="true" /> Rewind to here
        </button>
      )}
    </li>
  );
}

export default function AgentPanel({ items, running, defaultMode = 'act', draft = null, files = [], canAttachImages = false, onUpload, onCommand, onSend, onStop, onDecide, onReview, onRewind, modelPicker = null, reasoning = false, memory = {}, skills = [] }) {
  // `memory` outlives this component, so switching view doesn't lose the draft or turn Plan into Act
  const [text, setText] = useState(memory.text ?? '');
  const [permission, setPermission] = useState(memory.permission ?? (defaultMode === 'plan' ? 'plan' : 'ask'));
  const [effort, setEffort] = useState(memory.effort ?? '');
  const [plus, setPlus] = useState(false);
  const fileRef = useRef(null);
  const mode = permission === 'plan' ? 'plan' : 'act';
  const listRef = useRef(null);
  const inputRef = useRef(null);
  const [cursor, setCursor] = useState(0);
  const [highlight, setHighlight] = useState(0);
  const [dismissed, setDismissed] = useState(false); // Escape closes the menu until the text changes
  const [help, setHelp] = useState(false);
  const [images, setImages] = useState(memory.images ?? []); // { id, name, url }
  const [note, setNote] = useState('');

  useEffect(() => { Object.assign(memory, { text, permission, effort, images }); }, [memory, text, permission, effort, images]);

  const commands = commandMatches(text, skills);
  const mention = commands.length ? null : mentionAt(text, cursor);
  const options = dismissed ? []
    : help ? COMMANDS.map((c) => ({ value: c.name, hint: c.hint }))
      : commands.length ? commands.map((c) => ({ value: c.name, hint: c.hint }))
        : mention ? rankFiles(files, mention.query).map((path) => ({ value: path })) : [];
  const active = Math.min(highlight, Math.max(options.length - 1, 0));

  const edit = (value, at) => {
    setText(value);
    setCursor(at ?? value.length);
    setHighlight(0);
    setDismissed(false);
    setHelp(false);
  };

  const runCommand = (name) => {
    // A skill takes a request after its name, so it goes into the box instead of running.
    if (!COMMANDS.some((c) => c.name === name)) { edit(`${name} `); return; }
    edit('');
    if (name === '/help') { setHelp(true); return; }
    if (name === '/plan' || name === '/act') { setPermission(name === '/plan' ? 'plan' : 'ask'); return; }
    if (running) return;
    if (name === '/review') onSend(REVIEW_PROMPT, 'plan', false);
    else if (name === '/init') onSend(INIT_PROMPT, 'act', false);
    else onCommand?.(name.slice(1));
  };

  const pick = (option) => {
    if (option.value.startsWith('/') && (help || commands.length)) { runCommand(option.value); return; }
    const next = `${text.slice(0, mention.start)}@${option.value} `;
    edit(next + text.slice(cursor), next.length);
    requestAnimationFrame(() => inputRef.current?.setSelectionRange(next.length, next.length));
  };

  const addImages = async (list) => {
    const found = [...list].filter((f) => f.type.startsWith('image/'));
    if (!found.length) return false;
    if (!canAttachImages) { setNote("This model can't read images."); return true; }
    setNote('');
    let room = MAX_IMAGES - images.length;
    for (const file of found) {
      if (!IMAGE_TYPES.includes(file.type) || file.size > MAX_IMAGE_BYTES) { setNote('Images must be PNG, JPEG or WebP, up to 5 MB each.'); continue; }
      if (room <= 0) { setNote(`Attach at most ${MAX_IMAGES} images.`); break; }
      room -= 1;
      try {
        const { image_id: id } = await onUpload(file);
        setImages((current) => [...current, { id, name: file.name || 'screenshot', url: URL.createObjectURL(file) }]);
      } catch (err) {
        setNote(err.message);
      }
    }
    return true;
  };

  const removeImage = (id) => setImages((current) => current.filter((i) => i.id !== id));

  useEffect(() => { // a session created as "plan first" starts in Plan, once
    if (memory.startMode === defaultMode) return;
    memory.startMode = defaultMode;
    if (defaultMode === 'plan') setPermission('plan');
  }, [defaultMode, memory]);
  // After a rewind the rewound message comes back into the box, to edit and send again.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!draft?.text || memory.draft === draft.n) return; // a rewound message is put back once
    memory.draft = draft.n;
    setText(draft.text);
  }, [draft?.n]);
  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [items]);

  const send = () => {
    const value = text.trim();
    if (commands.length === 1 && commands[0].name === value && !commands[0].skill) { runCommand(value); return; }
    if (!value || running) return;
    if (images.length && !canAttachImages) { setNote("This model can't read images. Remove them or pick another model."); return; }
    const mentioned = mentionedFiles(value, files);
    if (mentioned.length > MAX_MENTIONS) { setNote(`Mention at most ${MAX_MENTIONS} files.`); return; }
    const extra = { files: mentioned, images: images.map((i) => i.id) };
    if (permission === 'auto') extra.auto_run = true;
    if (reasoning && effort) extra.effort = effort;
    onSend(value, mode, permission === 'edits' || permission === 'auto', extra);
    edit('');
    setImages([]);
    setNote('');
  };

  // Images are uploaded; other files are text and go into the message itself.
  const addFiles = async (list) => {
    const found = [...list];
    await addImages(found);
    for (const file of found.filter((f) => !f.type.startsWith('image/'))) {
      const content = await file.text();
      if (content.includes('\u0000')) { setNote(`${file.name} isn't a text file.`); continue; }
      const block = `\n\nAttached file ${file.name}:\n\`\`\`\n${content}\n\`\`\``;
      setText((current) => {
        if ((current + block).length > 20000) { setNote(`${file.name} is too large to attach. Put it in the folder and mention it with @.`); return current; }
        return current + block;
      });
    }
  };

  const onKeyDown = (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'u') { e.preventDefault(); fileRef.current?.click(); return; }
    if (options.length) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        setHighlight((active + (e.key === 'ArrowDown' ? 1 : options.length - 1)) % options.length);
        return;
      }
      if (e.key === 'Escape') { e.preventDefault(); setDismissed(true); setHelp(false); return; }
      if (e.key === 'Tab' || (e.key === 'Enter' && !e.shiftKey)) { e.preventDefault(); pick(options[active]); return; }
    }
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
  };

  // While a turn runs its to-do list stays pinned above the conversation; afterwards it sits with the turn.
  const turnStart = items.findLastIndex((i) => i.kind === 'user');
  const pinned = running ? items.find((i, n) => n > turnStart && i.kind === 'todo') : null;

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      {pinned && <div className="py-2 px-[max(1rem,calc((100%-48rem)/2))]"><TodoList items={pinned.items} running /></div>}
      <ol ref={listRef} aria-label="Agent conversation" aria-live="polite" className="flex-1 min-h-0 overflow-y-auto py-3 px-[max(1rem,calc((100%-48rem)/2))] flex flex-col gap-3">
        {items.length === 0 && (
          <li className="text-xs text-text-muted">Ask the agent to explain, fix or build something in the connected folder.</li>
        )}
        {items.map((item) => {
          if (item.kind === 'todo') return item === pinned ? null : <li key={item.key}><TodoList items={item.items} /></li>;
          if (item.kind === 'tool') return <ToolCard key={item.key} item={item} />;
          if (item.kind === 'approval') return <ApprovalCard key={item.key} item={item} onDecide={onDecide} onReview={onReview} />;
          if (item.kind === 'user') return <UserTurn key={item.key} item={item} running={running} onRewind={onRewind} />;
          if (item.kind === 'compacted') {
            return (
              <li key={item.key} className="border-y border-border py-1.5 text-center text-xs text-text-muted">
                <details>
                  <summary className="cursor-pointer">Earlier messages summarized</summary>
                  <p className="mt-1 whitespace-pre-wrap text-left">{item.summary}</p>
                </details>
              </li>
            );
          }
          if (item.kind === 'notice') {
            return <li key={item.key} role={item.tone === 'error' ? 'alert' : undefined} className={`text-xs ${item.tone === 'error' ? 'text-red-600' : 'text-text-muted'}`}>{item.text}</li>;
          }
          return <li key={item.key} className="min-w-0 text-sm text-text-primary"><MarkdownMessage content={item.text} /></li>;
        })}
        {running && <li className="text-xs text-text-muted flex items-center gap-1.5"><Loader2 size={12} className="animate-spin" aria-hidden="true" /> Working…</li>}
      </ol>

      <form onSubmit={(e) => { e.preventDefault(); send(); }} className="pt-2 pb-4 px-[max(1rem,calc((100%-48rem)/2))] flex flex-col gap-2">
        <label htmlFor="agent-input" className="sr-only">Message the agent</label>
        {options.length > 0 && (
          <ul role="listbox" aria-label={mention && !help ? 'Files' : 'Commands'} className="max-h-56 overflow-y-auto rounded-lg border border-border bg-surface p-1 text-xs">
            {options.map((option, i) => (
              <li key={option.value} role="option" aria-selected={i === active} ref={i === active ? (el) => el?.scrollIntoView({ block: 'nearest' }) : undefined}>
                <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => pick(option)}
                  className={`flex w-full items-baseline gap-2 rounded-md px-2 py-1 text-left ${i === active ? 'bg-surface-muted' : ''}`}>
                  <span className="truncate font-mono text-text-primary">{option.value}</span>
                  {option.hint && <span className="truncate text-text-muted">{option.hint}</span>}
                </button>
              </li>
            ))}
          </ul>
        )}
        {images.length > 0 && (
          <ul aria-label="Attached images" className="flex flex-wrap gap-2">
            {images.map((image) => (
              <li key={image.id} className="relative">
                <img src={image.url} alt={image.name} className="h-14 w-14 rounded-md border border-border object-cover" />
                <button type="button" onClick={() => removeImage(image.id)} aria-label={`Remove ${image.name}`}
                  className="absolute -right-1 -top-1 rounded-full border border-border bg-surface p-0.5"><X size={10} aria-hidden="true" /></button>
              </li>
            ))}
          </ul>
        )}
        {note && <p role="alert" className="text-xs text-amber-700 dark:text-amber-400">{note}</p>}
        <div className="rounded-2xl border border-border bg-canvas p-2 flex flex-col gap-1 focus-within:border-accent">
        <textarea
          id="agent-input"
          ref={inputRef}
          value={text}
          onChange={(e) => edit(e.target.value, e.target.selectionStart)}
          onSelect={(e) => setCursor(e.target.selectionStart)}
          onKeyDown={onKeyDown}
          onPaste={(e) => { if (e.clipboardData.files.length) { e.preventDefault(); addImages(e.clipboardData.files); } }}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => { e.preventDefault(); addImages(e.dataTransfer.files); }}
          rows={3}
          maxLength={20000}
          placeholder={running ? 'The agent is working…' : 'Describe a task. / for commands, @ for files.'}
          className="w-full resize-none bg-transparent px-2 pt-1 text-sm text-text-primary outline-none"
        />
          <div className="flex items-center gap-1 text-xs">
            <div className="relative" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setPlus(false); }}>
              <button type="button" onClick={() => setPlus(!plus)} aria-expanded={plus} aria-label="Add" title="Add"
                className="flex h-8 w-8 items-center justify-center rounded-full hover:bg-surface-muted"><Plus size={16} aria-hidden="true" /></button>
              {plus && (
                <div className="absolute bottom-10 left-0 z-20 w-60 rounded-xl border border-border bg-surface p-1 shadow-lg">
                  <button type="button" onClick={() => { setPlus(false); fileRef.current?.click(); }} className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left hover:bg-surface-muted">
                    <Paperclip size={14} aria-hidden="true" /> Add files or photos <kbd className="ml-auto text-text-muted">Ctrl+U</kbd>
                  </button>
                  <button type="button" onClick={() => { setPlus(false); edit('/'); inputRef.current?.focus(); }} className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left hover:bg-surface-muted">
                    <SquareSlash size={14} aria-hidden="true" /> Slash commands
                  </button>
                  <Link to="/integrations" className="flex items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-surface-muted">
                    <Blocks size={14} aria-hidden="true" /> Plugins
                  </Link>
                </div>
              )}
            </div>
            <input ref={fileRef} type="file" multiple hidden onChange={(e) => { addFiles(e.target.files); e.target.value = ''; }} />
            <PermissionMenu value={permission} onChange={setPermission} />
            <span className="ml-auto flex min-w-0 items-center gap-1">
              {modelPicker}
              {reasoning && <Menu value={effort} options={EFFORTS} onChange={setEffort} label="Effort" right />}
              {running ? (
                <button type="button" onClick={onStop} className="h-8 px-3 rounded-full border border-border font-semibold flex items-center gap-1.5 hover:bg-surface-muted">
                  <Square size={12} aria-hidden="true" /> Stop
                </button>
              ) : (
                <button type="submit" disabled={!text.trim()} aria-label="Send" title="Send" className="h-8 w-8 rounded-full bg-primary text-white flex items-center justify-center disabled:opacity-50">
                  <Send size={14} aria-hidden="true" />
                </button>
              )}
            </span>
          </div>
        </div>
      </form>
    </div>
  );
}
