// ─── Nova Code command terminal state ───────────────────────
// Pure: the line being typed, history, the current folder and the running call.
// Commands run one at a time; `cd` is handled here (the driver starts a fresh
// shell for every command), everything else goes to the driver as run_command.

export const MAX_HISTORY = 100;

export const initialTerminal = Object.freeze({ cwd: '.', line: '', history: [], historyIndex: null, running: null });

export function reduceTerminal(state, action) {
  switch (action?.type) {
    case 'type': {
      if (state.running) return state;
      const text = [...String(action.text ?? '').split(/\r?\n/)[0]]
        .filter((ch) => ch.charCodeAt(0) >= 32 && ch.charCodeAt(0) !== 127).join('');
      return text ? { ...state, line: state.line + text, historyIndex: null } : state;
    }
    case 'key': {
      if (state.running) return state;
      const { history } = state;
      if (action.key === 'Backspace') return { ...state, line: state.line.slice(0, -1) };
      if (action.key === 'ArrowUp' && history.length) {
        const index = state.historyIndex === null ? history.length - 1 : Math.max(0, state.historyIndex - 1);
        return { ...state, historyIndex: index, line: history[index] };
      }
      if (action.key === 'ArrowDown' && state.historyIndex !== null) {
        const index = state.historyIndex + 1;
        return index >= history.length ? { ...state, historyIndex: null, line: '' } : { ...state, historyIndex: index, line: history[index] };
      }
      return state;
    }
    case 'started':
      return { ...state, running: action.callId };
    case 'finished':
      return { ...state, running: null };
    case 'cd':
      return { ...state, cwd: action.cwd };
    default:
      return state;
  }
}

/** Enter: returns the new state and the command to run (null when nothing should run). */
export function submitLine(state) {
  if (state.running) return { state, submit: null };
  const command = state.line;
  const trimmed = command.trim();
  let history = state.history;
  if (trimmed && history.at(-1) !== command) history = [...history, command].slice(-MAX_HISTORY);
  return { state: { ...state, line: '', history, historyIndex: null }, submit: command };
}

export function parseCd(line) {
  const match = /^\s*cd(?:\s+(.*?))?\s*$/i.exec(String(line));
  if (!match) return null;
  const target = (match[1] || '/').replace(/^(["'])(.*)\1$/, '$2');
  return { target: target || '/' };
}

/** The folder `cd target` leads to from cwd, relative to the root ("." for the root), or null if it would leave it. */
export function joinCwd(cwd, target) {
  const absolute = /^[\\/]/.test(target);
  const parts = absolute || cwd === '.' ? [] : cwd.split('/');
  for (const part of String(target).split(/[\\/]+/)) {
    if (!part || part === '.') continue;
    if (part === '..') {
      if (!parts.length) return null;
      parts.pop();
    } else parts.push(part);
  }
  return parts.length ? parts.join('/') : '.';
}

/**
 * What an agent command has printed since it was last written, or null when nothing is new.
 * `seen` (callId -> what was written) is updated; output may have been trimmed from the front.
 */
export function agentDelta(seen, block) {
  const before = seen.get(block.callId);
  if (before?.ended) return null;
  const output = String(block.output || '');
  const ended = block.status !== 'running';
  const old = before?.output || '';
  let text = output;
  if (output.startsWith(old)) text = output.slice(old.length);
  else {
    const anchor = old.slice(-200);
    const at = output.lastIndexOf(anchor);
    if (at >= 0) text = output.slice(at + anchor.length);
  }
  if (before && !text && !ended) return null;
  seen.set(block.callId, { output, ended });
  if (ended && output && !output.endsWith('\n')) text = `${text}\n`;
  return { header: !before, text, ended };
}

export const promptFor = (cwd, folderName) => `${folderName}${cwd === '.' ? '' : `/${cwd}`} › `;
