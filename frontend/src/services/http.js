// ─── HTTP Core ─────────────────────────────────────────
// The one authenticated transport for the whole app: token storage, the
// fetch wrapper with 401→refresh retry, WebSocket/asset URL helpers, blob
// downloads, and FastAPI error parsing. Feature modules (auth.api, agents.api,
// arena.api, chats.api) build on these primitives — no other file should talk
// to fetch() or localStorage tokens directly.
import { API_BASE, STORAGE_KEYS } from '../config/env.js';

export { API_BASE };

// ─── URL Helpers ───────────────────────────────────────
/** Resolve backend-relative URLs such as /outputs/... for UI assets. */
export function resolveApiUrl(pathOrUrl) {
  if (!pathOrUrl) return '';
  if (/^https?:\/\//i.test(pathOrUrl)) return pathOrUrl;
  const base = API_BASE.replace(/\/$/, '');
  const path = String(pathOrUrl).startsWith('/') ? pathOrUrl : `/${pathOrUrl}`;
  return `${base}${path}`;
}

/** WebSocket root ending in /api, on the same host as API_BASE. */
function wsApiRoot() {
  let wsBase;
  if (/^https?:\/\//i.test(API_BASE)) {
    wsBase = API_BASE.replace(/^http/i, (m) => (m.toLowerCase() === 'https' ? 'wss' : 'ws'));
  } else if (typeof window !== 'undefined') {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const path = String(API_BASE || '/api').replace(/\/$/, '');
    wsBase = `${proto}//${window.location.host}${path.startsWith('/') ? path : `/${path}`}`;
  } else {
    wsBase = String(API_BASE || '/api').replace(/\/$/, '');
  }

  // Backend socket routes live under /api; add it when the base is a bare origin.
  const root = wsBase.replace(/\/$/, '');
  return /\/api$/i.test(root) ? root : `${root}/api`;
}

// Browsers cannot set headers on WebSockets, and addresses end up in logs. So the address carries
// a ticket that works once, for a few seconds, and never the access token.
async function socketTicket() {
  if (!getAccessToken()) return null;
  const res = await apiFetch('/api/auth/ws-ticket', { method: 'POST', signal: AbortSignal.timeout(8000) });
  if (!res.ok) throw new Error('ws_ticket_failed');
  return (await res.json()).ticket;
}

/** WebSocket URL for live execution traces (same host as API_BASE). Works for one connection. */
export async function getTraceWebSocketUrl(traceId) {
  if (!traceId) return '';
  const url = `${wsApiRoot()}/ws/trace/${encodeURIComponent(traceId)}`;
  const ticket = await socketTicket();
  return ticket ? `${url}?ticket=${encodeURIComponent(ticket)}` : url;
}

const CODE_ROLES = new Set(['ui', 'driver']);

/** WebSocket URL for a Nova Code session; role is 'ui' or 'driver'. Works for one connection. */
export async function getCodeWebSocketUrl(sessionId, role) {
  if (!sessionId) return '';
  if (!CODE_ROLES.has(role)) throw new Error(`invalid Nova Code role: ${role}`);
  const params = new URLSearchParams();
  const ticket = await socketTicket();
  if (ticket) params.set('ticket', ticket);
  params.set('role', role);
  return `${wsApiRoot()}/code/ws/${encodeURIComponent(sessionId)}?${params}`;
}

// ─── Token Management ──────────────────────────────────
export function getAccessToken() {
  return localStorage.getItem(STORAGE_KEYS.accessToken);
}

// The desktop app keeps the refresh token outside the page (Windows Credential Manager).
let refreshStore = null;
let storedRefresh = null;

export async function setRefreshStore(store) {
  refreshStore = store;
  storedRefresh = store ? (await store.load()) || null : null;
  if (store) localStorage.removeItem(STORAGE_KEYS.refreshToken);
}

export function getRefreshToken() {
  return refreshStore ? storedRefresh : localStorage.getItem(STORAGE_KEYS.refreshToken);
}

export function setTokens(access, refresh) {
  localStorage.setItem(STORAGE_KEYS.accessToken, access);
  if (!refreshStore) {
    localStorage.setItem(STORAGE_KEYS.refreshToken, refresh);
  } else if (refresh !== storedRefresh) {
    storedRefresh = refresh;
    refreshStore.save(refresh).catch?.(() => {}); // still signed in until the app closes
  }
}

export function setAccessToken(access) {
  localStorage.setItem(STORAGE_KEYS.accessToken, access);
}

export function clearTokens() {
  localStorage.removeItem(STORAGE_KEYS.accessToken);
  localStorage.removeItem(STORAGE_KEYS.refreshToken);
  if (refreshStore) {
    storedRefresh = null;
    refreshStore.clear().catch?.(() => {});
  }
}

// ─── Error Parsing ─────────────────────────────────────
/** Parse FastAPI `detail` (string or validation array) from error JSON. */
export function parseApiErrorDetail(err) {
  if (!err || typeof err !== 'object') return null;
  const d = err.detail;
  if (typeof d === 'string') return d;
  if (d && typeof d === 'object') {
    if (d.message) return d.message;
    if (d.msg) return d.msg;
  }
  if (Array.isArray(d)) {
    return d
      .map((item) => (item && typeof item === 'object' && (item.msg || item.message) ? (item.msg || item.message) : String(item)))
      .filter(Boolean)
      .join(', ');
  }
  if (typeof err.message === 'string') return err.message;
  return null;
}

// ─── Daily File Quota Header Helpers ───────────────────
export const DAILY_FILE_REMAINING_EVENT = 'meridian:daily_file_remaining';

/** Read X-Daily-File-Remaining header as a non-negative integer, or null if absent. */
export function extractDailyFileRemaining(res) {
  const raw = res?.headers?.get?.('X-Daily-File-Remaining');
  if (raw === null || raw === undefined || raw === '') return null;
  const num = Number(raw);
  return Number.isFinite(num) && num >= 0 ? Math.floor(num) : null;
}

/** Notify active UI hooks when a response updates daily remaining file quota. */
export function emitDailyFileRemaining(remaining) {
  if (typeof remaining !== 'number' || !Number.isFinite(remaining) || remaining < 0) return;
  if (typeof window !== 'undefined' && typeof CustomEvent !== 'undefined') {
    window.dispatchEvent(new CustomEvent(DAILY_FILE_REMAINING_EVENT, { detail: { remaining } }));
  }
}

// ─── Auth Failure Handler ──────────────────────────────
export function handleAuthFailure() {
  clearTokens();
  try {
    localStorage.removeItem(STORAGE_KEYS.user);
  } catch (_) {}
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('meridian:auth_expired'));
  }
}

// ─── Deduplicated In-Flight Refresh ────────────────────
let inFlightRefresh = null;
const INVALID_SESSION = new Set([400, 401, 403, 422]);

export async function refreshAccessToken() {
  if (inFlightRefresh) {
    return inFlightRefresh;
  }

  const refreshToken = getRefreshToken();
  if (!refreshToken) {
    handleAuthFailure();
    return false;
  }

  inFlightRefresh = (async () => {
    try {
      const res = await fetch(`${API_BASE}/api/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });

      // Another tab renewed or ended this session while we waited: its result stands.
      const current = getRefreshToken();
      if (current !== refreshToken) return Boolean(current);

      if (!res.ok) {
        // "Too many requests" or a server problem says nothing about the session.
        if (INVALID_SESSION.has(res.status)) handleAuthFailure();
        return false;
      }

      const data = await res.json();
      if (!data?.access_token) {
        handleAuthFailure();
        return false;
      }

      // The server replaces the refresh token on every use; an older server does not.
      setTokens(data.access_token, data.refresh_token || refreshToken);
      return true;
    } catch {
      return false;
    } finally {
      inFlightRefresh = null;
    }
  })();

  return inFlightRefresh;
}

/** End a session on the server. The caller has already forgotten the tokens. */
export async function revokeSession(access, refresh) {
  if (!refresh) return;
  const post = (path, refreshToken, token) => fetch(`${API_BASE}${path}`, {
    method: 'POST',
    keepalive: true, // still sent if the tab closes right after signing out
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify({ refresh_token: refreshToken }),
  });
  try {
    const res = await post('/api/auth/logout', refresh, access);
    if (res.status !== 401) return;
    // The short-lived access token had lapsed; ending the session needs a current one.
    const renewed = await post('/api/auth/refresh', refresh);
    if (!renewed.ok) return;
    const data = await renewed.json();
    await post('/api/auth/logout', data.refresh_token || refresh, data.access_token);
  } catch {
    /* offline: the tokens are gone from this browser and expire on their own */
  }
}

// ─── Authenticated Fetch Wrapper ───────────────────────
export async function apiFetch(path, options = {}) {
  const { _retry, ...fetchOptions } = options;
  const token = getAccessToken();
  const isFormData = typeof FormData !== 'undefined' && fetchOptions.body instanceof FormData;
  const headers = {
    ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...fetchOptions.headers,
  };

  const isAuthEndpoint = (
    path.startsWith('/api/auth/refresh') ||
    path.startsWith('/api/auth/login') ||
    path.startsWith('/api/auth/register')
  );

  const cleanPath = (API_BASE.endsWith('/api') && path.startsWith('/api/'))
    ? path.slice(4)
    : path;

  let res = await fetch(`${API_BASE}${cleanPath}`, { ...fetchOptions, headers });

  // If 401 on an authenticated endpoint, not already retried, and a refresh token exists
  if (res.status === 401 && !_retry && !isAuthEndpoint && getRefreshToken()) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      const retryToken = getAccessToken();
      const retryHeaders = {
        ...headers,
        ...(retryToken ? { Authorization: `Bearer ${retryToken}` } : {}),
      };
      res = await fetch(`${API_BASE}${cleanPath}`, {
        ...fetchOptions,
        headers: retryHeaders,
      });
    }
  }

  return res;
}

// ─── Authenticated File Download ───────────────────────
/** Trigger browser download from an authenticated GET that returns a file/blob. */
export async function downloadAuthenticatedFile(path, fallbackFilename) {
  const token = getAccessToken();
  let res = await fetch(`${API_BASE}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });

  if (res.status === 401 && getRefreshToken()) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      res = await fetch(`${API_BASE}${path}`, {
        headers: { Authorization: `Bearer ${getAccessToken()}` },
      });
    }
  }

  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(
      typeof err.detail === 'string' ? err.detail : err.detail || `Download failed (${res.status})`
    );
  }

  const blob = await res.blob();
  const disposition = res.headers.get('Content-Disposition') || '';
  const match = disposition.match(/filename="?([^";\n]+)"?/i);
  const filename = match ? match[1] : fallbackFilename;

  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
