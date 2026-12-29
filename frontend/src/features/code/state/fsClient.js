// ─── Nova Code: the page's own requests to the driver ─────
// List, read, save and run, over the session socket. The server forwards these
// to the driver without asking for approval (they are the user's own actions)
// and only accepts ids that start with "ui-". Pure: no React, no DOM.

export const FILE_OP_TIMEOUT_MS = 30000;
const LONG_OPS = new Set(['run_command', 'git.push', 'git.commit']);

const defaultId = () => `ui-${globalThis.crypto.randomUUID()}`;

function failure(code, message) {
  const err = new Error(message || code);
  err.code = code;
  return err;
}

export function createFsClient({ send, newId = defaultId, timers = globalThis }) {
  const pending = new Map(); // callId -> { resolve, reject, onOutput, timer }

  function settle(callId) {
    const entry = pending.get(callId);
    if (!entry) return null;
    pending.delete(callId);
    if (entry.timer != null) timers.clearTimeout(entry.timer);
    return entry;
  }

  function request(op, args = {}, { onOutput } = {}) {
    const callId = newId();
    const promise = new Promise((resolve, reject) => {
      const entry = { resolve, reject, onOutput, timer: null };
      // Commands, pushes and commits (hooks) end with their own result; file ops shouldn't hang.
      if (!LONG_OPS.has(op)) {
        entry.timer = timers.setTimeout(() => {
          if (settle(callId)) reject(failure('timeout', `The folder didn't answer (${op}).`));
        }, FILE_OP_TIMEOUT_MS);
      }
      pending.set(callId, entry);
    });
    promise.callId = callId;
    send('tool.request', { call_id: callId, op, args });
    return promise;
  }

  function handle(env) {
    const p = env?.payload || {};
    if (env?.type === 'tool.output') {
      const entry = pending.get(p.call_id);
      if (!entry) return false;
      entry.onOutput?.(String(p.text ?? ''));
      return true;
    }
    if (env?.type === 'tool.result') {
      const entry = settle(p.call_id);
      if (!entry) return false;
      if (p.ok) entry.resolve(p.data ?? {});
      else entry.reject(failure(p.error?.code || 'error', p.error?.message));
      return true;
    }
    return false;
  }

  function failAll(code) {
    for (const callId of [...pending.keys()]) settle(callId).reject(failure(code));
  }

  return {
    request,
    handle,
    failAll,
    cancel: (callId) => send('tool.cancel', { call_id: callId }),
    pendingCount: () => pending.size,
  };
}
