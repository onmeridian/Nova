import { useEffect, useRef } from 'react';
import { Group, Panel, Separator, useDefaultLayout } from 'react-resizable-panels';

// Files | editor over terminal | agent. Every edge drags; sizes are remembered.
const storage = typeof window !== 'undefined' ? window.localStorage : undefined;
const edge = 'bg-border transition-colors hover:bg-accent data-[separator-state=drag]:bg-accent focus-visible:bg-accent outline-none';

export default function IdeLayout({ explorer, editor, terminal, agent, terminalOpen }) {
  const outer = useDefaultLayout({ id: 'nova-code-layout', storage });
  const centre = useDefaultLayout({ id: 'nova-code-layout-centre', storage });
  // Hiding the terminal collapses it; it stays mounted so its folder, history,
  // scrollback and any running command survive.
  const terminalPanel = useRef(null);
  useEffect(() => {
    terminalPanel.current?.[terminalOpen ? 'expand' : 'collapse']();
  }, [terminalOpen]);
  return (
    <Group orientation="horizontal" className="h-full" defaultLayout={outer.defaultLayout} onLayoutChanged={outer.onLayoutChanged}>
      <Panel id="explorer" defaultSize="18%" minSize="10%" collapsible className="bg-surface">
        <aside aria-label="Explorer" className="h-full">{explorer}</aside>
      </Panel>
      <Separator className={`w-px ${edge}`} aria-label="Resize the file tree" />
      <Panel id="centre" minSize="25%">
        <Group orientation="vertical" className="h-full" defaultLayout={centre.defaultLayout} onLayoutChanged={centre.onLayoutChanged}>
          <Panel id="editor" minSize="20%">
            <section aria-label="Editor" className="h-full">{editor}</section>
          </Panel>
          <Separator className={`h-px ${edge}`} aria-label="Resize the terminal" />
          <Panel id="terminal" panelRef={terminalPanel} defaultSize="30%" minSize="10%" collapsible collapsedSize="0%">
            <section aria-label="Terminal" className="h-full border-t border-border">{terminal}</section>
          </Panel>
        </Group>
      </Panel>
      <Separator className={`w-px ${edge}`} aria-label="Resize the agent panel" />
      <Panel id="agent" defaultSize="28%" minSize="18%" className="bg-surface">
        <aside aria-label="Agent" className="flex h-full min-h-0 flex-col">{agent}</aside>
      </Panel>
    </Group>
  );
}
