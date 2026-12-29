// ─── Nova Code session client ──────────────────────────
// Holds one session WebSocket open: says hello with the last seq it saw so the
// gateway replays what was missed, drops duplicates, pings every 20 s and
// reconnects after 3 unanswered pings, backs off on drops, and gives up when
// the server refuses the session (close code 1008). The server's replay
// "epoch" changes when it rebuilds what it replays (a restart, a rewind):
// then everything held is stale, so onReset runs and the replay starts at 0.
// When the server says live sessions are unavailable (its shared store is down)
// the status is 'unavailable' and the client keeps retrying until a welcome.
import { getCodeWebSocketUrl } from '../../../services/http.js';
import { makeEnvelope, parseEnvelope } from '../protocol/envelope.js';

export const PING_INTERVAL_MS = 20000;
export const MAX_MISSED_PINGS = 3;
export const BACKOFF_MS = [500, 1000, 2000, 5000];
// A session that has never opened stops after this many failed attempts
// (bad address, server down, or a refusal that arrived as a plain drop).
export const MAX_ATTEMPTS_BEFORE_OPEN = 5;
const OPEN = 1;
const REFUSED = 1008;

export function createSessionClient({
  sessionId,
  role = 'ui',
  WebSocketImpl = globalThis.WebSocket,
  urlFor = getCodeWebSocketUrl,
  timers = globalThis,
  onEvent = () => {},
  onStatus = () => {},
  onReset = () => {},
}) {
  let ws = null;
  let lastSeq = 0;
  let epoch = null;
  let attempt = 0;
  let missed = 0;
  let pingTimer = null;
  let retryTimer = null;
  let stopped = false;
  let everConnected = false;
  let failedBeforeOpen = 0;
  let unavailable = false;
  let welcomed = false; // frames wait for the welcome: a socket the server then refuses would lose them
  let opening = 0; // the attempt still waiting for its address; 0 when none is
  let attempts = 0;
  const queue = [];

  const setStatus = (s) => onStatus(s);
  const raw = (env) => ws.send(JSON.stringify(env));

  function stopPing() {
    if (pingTimer !== null) timers.clearInterval(pingTimer);
    pingTimer = null;
  }

  function detach(sock) {
    sock.onopen = sock.onmessage = sock.onclose = sock.onerror = null;
  }

  function scheduleReconnect() {
    setStatus(unavailable ? 'unavailable' : 'reconnecting');
    const delay = BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)];
    attempt += 1;
    retryTimer = timers.setTimeout(() => {
      retryTimer = null;
      if (!stopped) open();
    }, delay);
  }

  function handleClose(code) {
    stopPing();
    ws = null;
    welcomed = false;
    if (!everConnected && !unavailable) failedBeforeOpen += 1;
    if (stopped || code === REFUSED || failedBeforeOpen >= MAX_ATTEMPTS_BEFORE_OPEN) {
      stopped = true;
      setStatus('closed');
      return;
    }
    scheduleReconnect();
  }

  function heartbeat() {
    if (missed >= MAX_MISSED_PINGS) {
      const dead = ws;
      detach(dead);
      dead.close(4000);
      handleClose(4000);
      return;
    }
    missed += 1;
    raw(makeEnvelope('ping', {}, { sessionId }));
  }

  function open() {
    if (!unavailable) setStatus(everConnected || attempt > 0 ? 'reconnecting' : 'connecting');
    const url = urlFor(sessionId, role);
    if (typeof url === 'string') {
      attach(url);
      return;
    }
    const mine = ++attempts;
    opening = mine;
    const settle = (next) => (value) => {
      if (opening !== mine) return; // closed, or opened again, in the meantime
      opening = 0;
      next(value);
    };
    url.then(settle(attach), settle(() => handleClose()));
  }

  function attach(url) {
    const sock = new WebSocketImpl(url);
    ws = sock;
    sock.onopen = () => {
      everConnected = true;
      attempt = 0;
      missed = 0;
      if (!unavailable) setStatus('open'); // otherwise wait for the welcome: the server may refuse again
      raw(makeEnvelope('hello', epoch ? { last_seq: lastSeq, epoch } : { last_seq: lastSeq }, { sessionId }));
      pingTimer = timers.setInterval(heartbeat, PING_INTERVAL_MS);
    };
    sock.onmessage = (event) => {
      const parsed = parseEnvelope(event.data);
      if (!parsed.ok) return;
      const env = parsed.env;
      if (env.type === 'pong') {
        missed = 0;
        return;
      }
      if (env.type === 'error' && env.payload?.code === 'live_unavailable') {
        unavailable = true;
        setStatus('unavailable');
      }
      if (env.type === 'welcome') {
        if (unavailable) {
          unavailable = false;
          setStatus('open');
        }
        const next = env.payload?.epoch;
        if (next && epoch && next !== epoch) {
          lastSeq = 0;
          onReset();
        }
        if (next) epoch = next;
        welcomed = true;
        while (queue.length) raw(queue.shift());
      }
      if (typeof env.seq === 'number') {
        if (env.seq <= lastSeq) return;
        lastSeq = env.seq;
      }
      onEvent(env);
    };
    sock.onclose = (event) => {
      detach(sock);
      handleClose(event?.code);
    };
  }

  return {
    connect() {
      stopped = false;
      if (!ws && !opening && retryTimer === null) open();
    },
    send(type, payload = {}, { turnId = null } = {}) {
      const env = makeEnvelope(type, payload, { sessionId, turnId });
      if (ws && ws.readyState === OPEN && welcomed) raw(env);
      else queue.push(env);
      return env;
    },
    close() {
      stopped = true;
      opening = 0;
      stopPing();
      if (retryTimer !== null) timers.clearTimeout(retryTimer);
      retryTimer = null;
      if (ws) {
        const sock = ws;
        detach(sock);
        ws = null;
        welcomed = false;
        sock.close(1000);
      }
      setStatus('closed');
    },
    get lastSeq() {
      return lastSeq;
    },
  };
}
