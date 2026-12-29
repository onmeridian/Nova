// ─── Nova Code agent panel state ─────────────────────────
// A pure reducer: session events in, chat items out. Items are
//   { kind: 'user' | 'agent' | 'notice', key, text, tone? }
//   { kind: 'tool', key, callId, tool, args, status, output, error }
//   { kind: 'approval', key, approvalId, approvalKind, path, diff, newFile, command, decision }
// where decision is null (pending), 'accepted', 'rejected' or 'expired'.
// A stored user turn also has { turnId, turnIndex, hasCheckpoint, interrupted, tokens } (Rewind to here),
// and, live only, usage: { turn, today, limit } from the usage event.
// state.rewind holds the rewind dialog's data: { plan, done, failed, error }; state.draft is
// { text, n } after a rewind, for the message box.

import { formatUsage, tokensText } from './usage.js';

const MAX_ITEMS = 400;
const MAX_OUTPUT = 20000;

export const initialTimeline = Object.freeze({ items: [], running: false, driver: null, lastSeq: 0, rewind: null, draft: null });

const RUN_END_TEXT = {
  cancelled: 'Stopped.',
  max_steps: 'Stopped after 25 steps. Send a follow-up to continue.',
  budget: 'Stopped: this run used its token budget. Send a follow-up to continue.',
  // The server sends the exact wording (with its configured numbers) in run.done.message; these are fallbacks.
  max_model_calls: 'Stopped: this turn reached its limit of model calls.',
  max_tool_calls: 'Stopped: this turn reached its limit of tool calls.',
  turn_tokens: 'Stopped: this turn reached its token limit.',
  session_tokens: 'Stopped: this session has used its tokens. Start a new session.',
  daily_tokens: "Stopped: you've used today's tokens. The limit resets at 00:00 UTC.",
  repeated_failure: 'This keeps failing, so I stopped. Tell me how to proceed.',
};

/** The line under a turn: live usage when this page saw it, else the stored turn's own tokens. */
export function turnUsageText(item) {
  if (item?.usage) return formatUsage({ turn_tokens: item.usage.turn, today_tokens: item.usage.today, daily_limit: item.usage.limit });
  return Number.isFinite(item?.tokens) ? tokensText(item.tokens) : '';
}

const push = (items, item) => [...items, item].slice(-MAX_ITEMS);
const update = (items, match, change) => items.map((item) => (match(item) ? { ...item, ...change(item) } : item));

function applyState(state, p) {
  let next = state;
  if ('driver_connected' in p) next = { ...next, driver: Boolean(p.driver_connected) };
  if ('running' in p) next = { ...next, running: Boolean(p.running) };
  if (typeof p.notice === 'string' && p.notice) {
    next = { ...next, items: push(next.items, { kind: 'notice', key: `notice-${next.lastSeq}-${next.items.length}`, tone: 'info', text: p.notice }) };
  }
  return next;
}

export function reduceTimeline(state, env) {
  if (!env || typeof env.type !== 'string') return state;
  if (env.type === 'timeline.reset') return { ...initialTimeline, draft: state.draft };
  if (env.type === 'rewind.clear') return { ...state, rewind: null };
  if (typeof env.seq === 'number') {
    if (env.seq <= state.lastSeq) return state;
    state = { ...state, lastSeq: env.seq };
  }
  const p = env.payload || {};
  const key = env.id || `${env.type}-${env.seq}`;

  switch (env.type) {
    case 'user.message':
      // Running comes from the server's session.state: a refused message never starts a run.
      return { ...state, items: push(state.items, {
        kind: 'user', key, text: String(p.text ?? ''), ...(p.images?.length ? { images: p.images.length } : {}),
      }) };
    case 'agent.delta': {
      // Streamed pieces of one reply share a message_id and grow one bubble.
      const last = state.items.at(-1);
      if (p.message_id && last?.kind === 'agent' && last.messageId === p.message_id) {
        return { ...state, items: [...state.items.slice(0, -1), { ...last, text: last.text + String(p.text ?? '') }] };
      }
      return { ...state, items: push(state.items, { kind: 'agent', key, messageId: p.message_id || null, text: String(p.text ?? '') }) };
    }
    case 'turn.stored':
      return {
        ...state,
        items: update(state.items, (i) => i.kind === 'user' && i.key === p.turn_id, () => ({
          turnId: p.turn_id, turnIndex: p.index, hasCheckpoint: Boolean(p.has_checkpoint),
          interrupted: p.stop_reason === 'interrupted',
          ...(Number.isFinite(p.tokens) ? { tokens: p.tokens } : {}),
        })),
      };
    case 'usage':
      return {
        ...state,
        items: update(state.items, (i) => i.kind === 'user' && i.turnId === p.turn_id, () => ({
          usage: { turn: Number(p.turn_tokens) || 0, today: Number(p.today_tokens) || 0, limit: Number(p.daily_limit) || 0 },
        })),
      };
    case 'code.rewind.plan.result':
      return { ...state, rewind: { plan: p, done: null, failed: [], error: p.error || null } };
    case 'code.rewound': {
      const failed = Array.isArray(p.failed) ? p.failed : [];
      if (p.error || failed.length || typeof p.user_text !== 'string') {
        return { ...state, rewind: { plan: state.rewind?.plan || null, done: null, failed, error: p.error || null } };
      }
      const at = state.items.findIndex((i) => i.kind === 'user' && i.key === p.turn_id);
      const items = at >= 0 ? state.items.slice(0, at) : state.items;
      return { ...state, items, rewind: { plan: null, done: p, failed: [], error: null },
        draft: { text: p.user_text, n: (state.draft?.n || 0) + 1 } };
    }
    case 'session.compacted':
      return { ...state, items: push(state.items, { kind: 'compacted', key, summary: String(p.summary ?? '') }) };
    case 'agent.todo': {
      // One list per turn: later updates replace it where it first appeared.
      const items = Array.isArray(p.items) ? p.items : [];
      const turnStart = state.items.findLastIndex((i) => i.kind === 'user');
      const at = state.items.findIndex((i, n) => n > turnStart && i.kind === 'todo');
      if (at < 0) return { ...state, items: push(state.items, { kind: 'todo', key, items }) };
      return { ...state, items: state.items.map((i, n) => (n === at ? { ...i, items } : i)) };
    }
    case 'agent.step': {
      const exists = state.items.some((i) => i.kind === 'tool' && i.callId === p.call_id);
      if (!exists) {
        return {
          ...state,
          items: push(state.items, {
            kind: 'tool', key, callId: p.call_id, tool: p.tool, args: p.args || {},
            status: p.status || 'running', output: '', error: p.error || null,
            ...(p.auto ? { auto: true, diff: p.diff || '' } : {}),
            ...(p.connector ? { connector: p.connector, action: p.action } : {}),
          }),
        };
      }
      return {
        ...state,
        items: update(state.items, (i) => i.kind === 'tool' && i.callId === p.call_id,
          () => ({ status: p.status, error: p.error || null, exitCode: typeof p.exit_code === 'number' ? p.exit_code : null })),
      };
    }
    case 'tool.output':
      return {
        ...state,
        items: update(state.items, (i) => i.kind === 'tool' && i.callId === p.call_id,
          (i) => ({ output: (i.output + String(p.text ?? '')).slice(-MAX_OUTPUT) })),
      };
    case 'approval.request':
      return {
        ...state,
        items: push(state.items, {
          kind: 'approval', key, approvalId: p.approval_id, approvalKind: p.kind,
          path: p.path || null, diff: p.diff || '', newFile: Boolean(p.new_file),
          before: typeof p.before === 'string' ? p.before : null, after: typeof p.after === 'string' ? p.after : null,
          command: p.command || null, decision: null,
          message: p.message || null, files: Array.isArray(p.files) ? p.files : [],
          ...(p.kind === 'connector' ? { connector: p.connector, action: p.action, arguments: p.arguments || {} } : {}),
        }),
      };
    case 'approval.decision':
      return {
        ...state,
        items: update(state.items, (i) => i.kind === 'approval' && i.approvalId === p.approval_id && !i.decision,
          () => ({ decision: p.approved ? 'accepted' : 'rejected' })),
      };
    case 'run.done': {
      let items = update(state.items, (i) => i.kind === 'approval' && !i.decision, () => ({ decision: 'expired' }));
      items = update(items, (i) => i.kind === 'tool' && i.status === 'running', () => ({ status: 'stopped' }));
      const text = p.reason === 'error' ? (p.message || 'The agent hit an error.')
        : (RUN_END_TEXT[p.reason] && (p.message || RUN_END_TEXT[p.reason]));
      if (text) items = push(items, { kind: 'notice', key, tone: p.reason === 'error' ? 'error' : 'info', text });
      return { ...state, running: false, items };
    }
    case 'welcome':
      return applyState(state, p.state || {});
    case 'session.state':
      return applyState(state, p);
    case 'error': {
      const text = String(p.message || p.code || 'Error');
      const last = state.items.at(-1);
      if (last?.kind === 'notice' && last.tone === 'error' && last.text === text) return state; // e.g. each retry while down
      return { ...state, items: push(state.items, { kind: 'notice', key, tone: 'error', text }) };
    }
    default:
      return state;
  }
}

/** Agent run_command steps, running or ended, for the terminal's `agent ›` blocks. */
export function agentCommands(state) {
  return state.items
    .filter((i) => i.kind === 'tool' && i.tool === 'run_command' && ['running', 'done', 'failed', 'stopped'].includes(i.status))
    .map((i) => ({ callId: i.callId, command: String(i.args?.command ?? ''), output: i.output, status: i.status, exitCode: i.exitCode ?? null }));
}
