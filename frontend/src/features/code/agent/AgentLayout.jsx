import { useEffect, useRef, useState } from 'react';
import { Group, Panel, Separator } from 'react-resizable-panels';
import { FileDiff, FolderTree, Globe, MessageCircle, SquareTerminal, X } from 'lucide-react';
import { PANELS } from './shortcuts.js';

// Chat in the middle; one side panel at a time, chosen from the rail or its shortcut.
const ICONS = { changes: FileDiff, browser: Globe, files: FolderTree, terminal: SquareTerminal, side: MessageCircle };
const WIDTH_KEY = 'nova_code_panel_width';

function savedWidth() {
  try {
    return Number(window.localStorage.getItem(WIDTH_KEY)) || 45;
  } catch {
    return 45;
  }
}

export default function AgentLayout({ chat, panels, panel, onPanel }) {
  const side = useRef(null);
  // A panel is built when first opened and then kept, so closing it loses nothing.
  const [visited, setVisited] = useState(() => new Set());
  if (panel && !visited.has(panel)) setVisited(new Set(visited).add(panel));

  useEffect(() => {
    if (panel) side.current?.resize(`${savedWidth()}%`);
    else side.current?.collapse();
  }, [panel]);

  const remember = (size) => {
    if (size.asPercentage < 5) return;
    try {
      window.localStorage.setItem(WIDTH_KEY, String(Math.round(size.asPercentage)));
    } catch {
      // private windows may refuse storage
    }
  };
  const offered = PANELS.filter((p) => panels[p.id]);

  return (
    <div className="flex h-full min-h-0">
      <Group orientation="horizontal" className="h-full min-w-0 flex-1">
        <Panel id="chat" minSize="30%">
          <section aria-label="Agent" className="flex h-full min-h-0 w-full flex-col bg-surface">{chat}</section>
        </Panel>
        <Separator className={`w-px bg-border hover:bg-accent focus-visible:bg-accent outline-none ${panel ? '' : 'hidden'}`} aria-label="Resize the side panel" />
        <Panel id="side" panelRef={side} defaultSize="0%" minSize="25%" collapsible collapsedSize="0%" onResize={remember} className="bg-surface">
          <aside aria-label="Side panel" className="flex h-full min-h-0 flex-col">
            {offered.filter((p) => visited.has(p.id)).map((p) => (
              <div key={p.id} className="flex h-full min-h-0 flex-col" hidden={p.id !== panel} style={p.id !== panel ? { display: 'none' } : undefined}>
                <div className="flex shrink-0 items-center gap-2 border-b border-border px-3 py-1.5 text-xs font-semibold">
                  {p.label}
                  <button type="button" onClick={() => onPanel(null)} aria-label={`Close ${p.label}`} className="ml-auto rounded p-1 text-text-muted hover:bg-surface-muted">
                    <X size={14} aria-hidden="true" />
                  </button>
                </div>
                <div className="min-h-0 flex-1">{panels[p.id]}</div>
              </div>
            ))}
          </aside>
        </Panel>
      </Group>
      {offered.length > 0 && <div role="toolbar" aria-label="Panels" aria-orientation="vertical" className="flex w-10 shrink-0 flex-col items-center gap-1 bg-surface py-2">
        {offered.map((p) => {
          const Icon = ICONS[p.id];
          return (
            <button key={p.id} type="button" onClick={() => onPanel(p.id === panel ? null : p.id)} aria-pressed={p.id === panel}
              aria-label={p.label} title={`${p.label} (${p.keys})`}
              className={`rounded-md p-2 ${p.id === panel ? 'bg-surface-muted text-text-primary' : 'text-text-muted hover:bg-surface-muted hover:text-text-primary'}`}>
              <Icon size={16} aria-hidden="true" />
            </button>
          );
        })}
      </div>}
    </div>
  );
}
