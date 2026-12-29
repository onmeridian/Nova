import { useEffect, useRef, useState } from 'react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { agentDelta, initialTerminal, joinCwd, parseCd, promptFor, reduceTerminal, submitLine } from './terminal.js';

// A command terminal: type a command, Enter runs it in the folder through the
// driver, output streams in, Ctrl+C stops it. Agent commands are shown as blocks
// when they finish. No stdin: interactive programs aren't supported.

const THEMES = {
  dark: { background: '#0d1117', foreground: '#d1d5db', cursor: '#d1d5db', selectionBackground: '#374151' },
  light: { background: '#ffffff', foreground: '#1f2937', cursor: '#1f2937', selectionBackground: '#cbd5e1' },
};
const DIM = '\x1b[2m';
const RESET = '\x1b[0m';
const crlf = (text) => String(text).replace(/\r?\n/g, '\r\n');

function endLine(data) {
  if (data?.killed) return '[stopped]';
  if (data?.timed_out) return '[stopped: it ran past its time limit]';
  if (data?.exit_code) return `[exit ${data.exit_code}]`;
  return '';
}

export default function TerminalPane({ fs, folderName, driverConnected, theme, agentCommands, onCommandDone }) {
  const box = useRef(null);
  const termRef = useRef(null);
  const state = useRef(initialTerminal);
  const shownAgent = useRef(new Map());
  const blocks = useRef([]);
  const [runningId, setRunningId] = useState(null);
  const latest = useRef({});
  Object.assign(latest.current, { fs, folderName, driverConnected, onCommandDone });

  useEffect(() => {
    const term = new Terminal({
      fontSize: 12, fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
      cursorBlink: true, convertEol: false, scrollback: 5000, theme: THEMES[theme === 'light' ? 'light' : 'dark'],
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(box.current);
    termRef.current = term;
    const observer = new ResizeObserver(() => { try { fit.fit(); } catch { /* hidden */ } });
    observer.observe(box.current);

    const prompt = () => promptFor(state.current.cwd, latest.current.folderName || 'folder');
    const redraw = () => term.write(`\r\x1b[2K${prompt()}${state.current.line}`);
    latest.current.redrawIdle = () => { if (!state.current.running) redraw(); };
    const apply = (action) => {
      state.current = reduceTerminal(state.current, action);
      setRunningId(state.current.running);
    };

    // Agent commands print here as they run; held back while the person's own command is running.
    const flushAgent = () => {
      for (const block of blocks.current) {
        const next = agentDelta(shownAgent.current, block);
        if (!next) continue;
        term.write('\r\x1b[2K');
        if (next.header) term.write(`${DIM}${block.label || 'agent'} › ${block.command}${RESET}\r\n`);
        if (next.text) term.write(crlf(next.text));
        const end = next.ended && endLine({ exit_code: block.exitCode, killed: block.status === 'stopped' });
        if (end) term.write(`${DIM}${end}${RESET}\r\n`);
      }
      redraw();
    };
    latest.current.showAgent = (all) => {
      blocks.current = all;
      if (!state.current.running) flushAgent();
    };

    async function run(command) {
      const { fs: client } = latest.current;
      const cd = parseCd(command);
      if (cd) {
        const target = joinCwd(state.current.cwd, cd.target);
        if (target === null) term.write("That's outside the project folder.\r\n");
        else {
          try {
            await client.request('list_dir', { path: target, depth: 1 });
            apply({ type: 'cd', cwd: target });
          } catch {
            term.write(`No such folder: ${cd.target}\r\n`);
          }
        }
        return;
      }
      const request = client.request('run_command', { command, cwd: state.current.cwd },
        { onOutput: (text) => term.write(crlf(text)) });
      apply({ type: 'started', callId: request.callId });
      try {
        const end = endLine(await request);
        if (end) term.write(`${DIM}${end}${RESET}\r\n`);
      } catch (err) {
        term.write(`${DIM}[${err.message}]${RESET}\r\n`);
      }
      apply({ type: 'finished' });
      latest.current.onCommandDone?.();
    }

    const sub = term.onData((data) => {
      if (!latest.current.driverConnected) return;
      if (data === '\x03') { // Ctrl+C
        if (state.current.running) latest.current.fs.cancel(state.current.running);
        else { term.write('^C\r\n'); state.current = { ...state.current, line: '' }; redraw(); }
        return;
      }
      if (state.current.running) return;
      if (data === '\r') {
        const { state: next, submit } = submitLine(state.current);
        state.current = next;
        term.write('\r\n');
        if (!submit || !submit.trim()) { redraw(); return; }
        run(submit.trim()).finally(flushAgent);
        return;
      }
      if (data === '\x7f' || data === '\b') apply({ type: 'key', key: 'Backspace' });
      else if (data === '\x1b[A') apply({ type: 'key', key: 'ArrowUp' });
      else if (data === '\x1b[B') apply({ type: 'key', key: 'ArrowDown' });
      else if (data.startsWith('\x1b')) return; // other escape sequences: ignore
      else apply({ type: 'type', text: data });
      redraw();
    });

    term.write(`${DIM}Commands run in your folder. Interactive programs and shell state (except cd) aren't supported.${RESET}\r\n`);
    redraw();
    return () => {
      sub.dispose();
      observer.disconnect();
      term.dispose();
      termRef.current = null;
    };
    // The terminal is created once; theme changes are applied below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => { latest.current.redrawIdle?.(); }, [folderName]);

  useEffect(() => {
    if (termRef.current) termRef.current.options.theme = THEMES[theme === 'light' ? 'light' : 'dark'];
  }, [theme]);

  useEffect(() => {
    latest.current.showAgent?.(agentCommands || []);
  }, [agentCommands]);

  return (
    <div className="relative h-full min-h-0 px-2 pt-1" style={{ background: THEMES[theme === 'light' ? 'light' : 'dark'].background }}>
      <div ref={box} className="h-full" role="application" aria-label="Terminal" />
      {runningId && (
        <button type="button" onClick={() => fs?.cancel(runningId)} title="Stop the running command (Ctrl+C)"
          className="absolute right-3 top-1 z-10 h-6 rounded border border-border bg-surface px-2 text-[11px] hover:bg-surface-muted">
          Stop
        </button>
      )}
      {!driverConnected && (
        <p className="pointer-events-none absolute right-3 top-1 text-[11px] text-text-muted">Connect a folder to run commands.</p>
      )}
    </div>
  );
}
