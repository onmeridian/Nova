// The agent window's side panels and their keys. Matched on the physical key, so layouts don't matter.
export const PANELS = [
  { id: 'changes', label: 'Changes', keys: 'Ctrl+Shift+D', code: 'KeyD', char: 'd', shift: true },
  { id: 'browser', label: 'Browser', keys: 'Ctrl+Shift+B', code: 'KeyB', char: 'b', shift: true },
  { id: 'files', label: 'Files', keys: 'Ctrl+Shift+F', code: 'KeyF', char: 'f', shift: true },
  { id: 'terminal', label: 'Terminal', keys: 'Ctrl+`', code: 'Backquote', char: '`', shift: false },
  { id: 'side', label: 'Side chat', keys: 'Ctrl+;', code: 'Semicolon', char: ';', shift: false },
];

export function panelForKey(event) {
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return null;
  return PANELS.find((p) => (event.code ? p.code === event.code : p.char === event.key?.toLowerCase()) && p.shift === event.shiftKey)?.id ?? null;
}
