// ─── Nova Code REST calls ──────────────────────────────
import { apiFetch, parseApiErrorDetail } from '../../services/http.js';

async function request(path, options) {
  const res = await apiFetch(path, options);
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const error = new Error(parseApiErrorDetail(data || {}) || `Nova Code request failed (${res.status})`);
    error.status = res.status;
    throw error;
  }
  return data;
}

/** Start a coding session: { session_id, ws_path, protocol }. model: a deployment id from listModels(). */
export async function startSession(workspace, mode = 'act', model = null) {
  return request('/api/code/sessions', {
    method: 'POST',
    body: JSON.stringify({ workspace, mode, ...(model ? { model } : {}) }),
  });
}

/** The models a new session may use, the default first: { models: [{ id, label }], default }. */
export async function listModels() {
  const data = await request('/api/code/models');
  return { models: Array.isArray(data?.models) ? data.models : [], default: data?.default || '' };
}

/** Use another model from the next message on: { model, model_label }. */
export async function changeSessionModel(sessionId, model) {
  return request(`/api/code/sessions/${encodeURIComponent(sessionId)}`, { method: 'PATCH', body: JSON.stringify({ model }) });
}

export async function renameSession(sessionId, title) {
  return request(`/api/code/sessions/${encodeURIComponent(sessionId)}/title`, { method: 'PUT', body: JSON.stringify({ title }) });
}

/** The person's connectors: { enabled, limit, connectors: [{ id, name, icon, tools, problem }] }. */
export async function listConnectors() {
  return request('/api/code/connectors');
}

export async function setSessionConnectors(sessionId, connectors) {
  return request(`/api/code/sessions/${encodeURIComponent(sessionId)}/connectors`, { method: 'PUT', body: JSON.stringify({ connectors }) });
}

/** Deletes the session and its messages for good. */
export async function removeSession(sessionId) {
  return request(`/api/code/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' });
}

/** Session details: { session_id, workspace, mode, created, driver_connected, model, model_label }. */
export async function getSession(sessionId) {
  return request(`/api/code/sessions/${encodeURIComponent(sessionId)}`);
}

/** A 12-hour driver token and the command that connects a local folder: { token, expires_in, command }. */
export async function getDriverCommand(sessionId) {
  return request(`/api/code/sessions/${encodeURIComponent(sessionId)}/driver-token`, { method: 'POST' });
}

/** The signed-in user's recent sessions (last 7 days), newest first:
 *  [{ session_id, workspace, mode, last_active, turn_count }]. */
export async function listSessions() {
  const data = await request('/api/code/sessions');
  return Array.isArray(data?.sessions) ? data.sessions : [];
}

/** Store a pasted screenshot for this session's next message: { image_id }. */
export async function uploadImage(sessionId, file) {
  const body = new FormData();
  body.append('file', file);
  return request(`/api/code/sessions/${encodeURIComponent(sessionId)}/images`, { method: 'POST', body });
}

/** A read-only question beside the session: { answer }. */
export async function askSide(sessionId, question, history) {
  return request(`/api/code/sessions/${encodeURIComponent(sessionId)}/side`, {
    method: 'POST',
    body: JSON.stringify({ question, history: history.slice(-10) }),
  });
}

/** Use the folder already connected to another session. */
export async function attachSession(sessionId, fromSession) {
  return request(`/api/code/sessions/${encodeURIComponent(sessionId)}/attach`, {
    method: 'POST',
    body: JSON.stringify({ from_session: fromSession }),
  });
}
