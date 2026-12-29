// ─── Nova Code session protocol ────────────────────────
// One JSON envelope for every message between the UI, the Code Gateway and a
// driver. Must stay in step with nova/code/protocol.py in the backend and
// docs/nova-code/protocol.schema.json there.

export const PROTOCOL_VERSION = 1;

export const MESSAGE_TYPES = Object.freeze([
  'hello', 'welcome',
  'user.message', 'agent.delta', 'agent.step', 'agent.todo', 'session.compacted',
  'tool.request', 'tool.output', 'tool.result',
  'approval.request', 'approval.decision',
  'run.cancel', 'run.done',
  'fs.event', 'session.state', 'ping', 'pong', 'error', 'tool.cancel', 'driver.attach',
  'turn.stored', 'code.rewind.plan', 'code.rewind.plan.result', 'code.rewind', 'code.rewound', 'code.commit.suggest', 'code.commit.suggestion', 'usage',
]);

const TYPE_SET = new Set(MESSAGE_TYPES);

function newId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID().replace(/-/g, '');
  return `${Date.now().toString(16)}${Math.random().toString(16).slice(2)}`;
}

/** Build an outgoing envelope. The server assigns `seq`. */
export function makeEnvelope(type, payload = {}, { sessionId, turnId = null } = {}) {
  if (!TYPE_SET.has(type)) throw new Error(`unknown message type: ${type}`);
  return {
    v: PROTOCOL_VERSION,
    type,
    session_id: sessionId,
    turn_id: turnId,
    seq: null,
    id: newId(),
    ts: new Date().toISOString(),
    payload: payload ?? {},
  };
}

/** Parse an incoming frame: { ok: true, env } or { ok: false, code }. */
export function parseEnvelope(text) {
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    return { ok: false, code: 'bad_json' };
  }
  if (!data || typeof data !== 'object' || Array.isArray(data)) return { ok: false, code: 'bad_envelope' };
  if (data.v !== PROTOCOL_VERSION) {
    return Number.isInteger(data.v) ? { ok: false, code: 'unsupported_version' } : { ok: false, code: 'bad_envelope' };
  }
  if (!TYPE_SET.has(data.type) || typeof data.session_id !== 'string' || !data.session_id) {
    return { ok: false, code: 'bad_envelope' };
  }
  if (data.payload != null && (typeof data.payload !== 'object' || Array.isArray(data.payload))) {
    return { ok: false, code: 'bad_envelope' };
  }
  return { ok: true, env: { ...data, payload: data.payload ?? {} } };
}
