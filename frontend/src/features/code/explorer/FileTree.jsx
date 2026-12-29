import { useEffect, useRef } from 'react';
import { ChevronDown, ChevronRight, FileText, Folder, FolderOpen, Loader2, RefreshCw } from 'lucide-react';
import { childrenOf, needsLoad } from './tree.js';

// The connected folder as a tree. State lives in CodeApp (quick open and
// fs.event share it); this component loads folders as they open.

function visibleRows(tree, path = '.', depth = 0, rows = []) {
  for (const node of childrenOf(tree, path)) {
    rows.push({ node, depth });
    if (node.type === 'folder' && node.expanded) visibleRows(tree, node.path, depth + 1, rows);
  }
  return rows;
}

const MARK_COLOUR = { modified: 'text-amber-600', added: 'text-green-600', conflict: 'text-red-600' };

export default function FileTree({ tree, dispatch, fs, onOpen, driverConnected, activePath, marks }) {
  const listRef = useRef(null);

  useEffect(() => {
    if (!driverConnected || !fs) return;
    const load = (path) => {
      dispatch({ type: 'loading', path });
      fs.request('list_dir', { path, depth: 1 })
        .then((data) => dispatch({ type: 'loaded', path, entries: data.entries }))
        .catch((err) => dispatch({ type: 'failed', path, error: err.code || err.message }));
    };
    if (needsLoad(tree, '.')) load('.');
    for (const node of Object.values(tree.nodes)) if (needsLoad(tree, node.path)) load(node.path);
  }, [tree, driverConnected, fs, dispatch]);

  if (!driverConnected) {
    return <p className="p-3 text-xs text-text-muted">Connect a folder to see its files.</p>;
  }

  const rows = visibleRows(tree);
  const focusRow = (index) => listRef.current?.querySelectorAll('[role="treeitem"]')[index]?.focus();

  function onKeyDown(event, index, node) {
    if (event.key === 'ArrowDown') { event.preventDefault(); focusRow(index + 1); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); focusRow(index - 1); }
    else if (event.key === 'ArrowRight' && node.type === 'folder' && !node.expanded) dispatch({ type: 'toggle', path: node.path });
    else if (event.key === 'ArrowLeft' && node.type === 'folder' && node.expanded) dispatch({ type: 'toggle', path: node.path });
    else if (event.key === 'Enter') {
      event.preventDefault();
      if (node.type === 'folder') dispatch({ type: 'toggle', path: node.path });
      else onOpen(node.path, { pin: true });
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between border-b border-border px-3 py-1.5">
        <span className="text-[11px] font-semibold uppercase tracking-wide text-text-muted">Files</span>
        <button type="button" aria-label="Refresh files" title="Refresh files"
          onClick={() => dispatch({ type: 'refreshAll' })}
          className="rounded p-1 text-text-muted hover:bg-canvas focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">
          <RefreshCw size={12} />
        </button>
      </div>
      <ul ref={listRef} role="tree" aria-label="Files" className="min-h-0 flex-1 overflow-auto py-1 text-xs">
        {tree.rootLoading && !tree.rootLoaded && (
          <li className="flex items-center gap-1 px-3 py-1 text-text-muted"><Loader2 size={12} className="animate-spin" /> Loading…</li>
        )}
        {tree.rootError && <li className="px-3 py-1 text-red-600">Couldn't list the folder ({tree.rootError}).</li>}
        {rows.map(({ node, depth }, index) => {
          const folder = node.type === 'folder';
          const Icon = folder ? (node.expanded ? FolderOpen : Folder) : FileText;
          const Chevron = node.expanded ? ChevronDown : ChevronRight;
          const mark = marks?.get(node.path);
          return (
            <li key={node.path} role="treeitem" tabIndex={index === 0 ? 0 : -1}
              aria-expanded={folder ? node.expanded : undefined}
              aria-selected={node.path === activePath}
              data-git={mark || undefined}
              onKeyDown={(e) => onKeyDown(e, index, node)}
              onClick={() => (folder ? dispatch({ type: 'toggle', path: node.path }) : onOpen(node.path, { pin: false }))}
              onDoubleClick={() => !folder && onOpen(node.path, { pin: true })}
              style={{ paddingLeft: 8 + depth * 12 }}
              className={`flex cursor-pointer items-center gap-1 py-0.5 pr-2 outline-none hover:bg-canvas focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent ${node.path === activePath ? 'bg-canvas font-medium' : ''}`}>
              {folder ? <Chevron size={12} className="shrink-0 text-text-muted" /> : <span className="w-3 shrink-0" />}
              <Icon size={13} className="shrink-0 text-text-muted" />
              <span className={`truncate ${MARK_COLOUR[mark] || ''}`}>{node.name}</span>
              {node.loading && <Loader2 size={11} className="ml-auto animate-spin text-text-muted" aria-label="Loading" />}
              {node.error && <span className="ml-auto text-[10px] text-red-600">{node.error}</span>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
