// ─── Models: what a person may use, their own connections, company policy ───
import { apiFetch, parseApiErrorDetail } from './http.js';

async function request(path, method = 'GET', body) {
  const res = await apiFetch(path, { method, ...(body ? { body: JSON.stringify(body) } : {}) });
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    const error = new Error(parseApiErrorDetail(data || {}) || `Request failed (${res.status})`);
    error.status = res.status;
    throw error;
  }
  return data;
}

export const apiGetModels = () => request('/api/models');
export const apiSaveModelPrefs = (prefs) => request('/api/models/prefs', 'PUT', prefs);
export const apiSaveConnection = (body, id) => (id
  ? request(`/api/models/connections/${encodeURIComponent(id)}`, 'PATCH', body)
  : request('/api/models/connections', 'POST', body));
export const apiDeleteConnection = (id) => request(`/api/models/connections/${encodeURIComponent(id)}`, 'DELETE');
export const apiTestConnection = (body) => request('/api/models/connections/test', 'POST', body);
export const apiGetModelPolicy = () => request('/api/admin/models/policy');
export const apiSaveModelPolicy = (changes) => request('/api/admin/models/policy', 'PUT', changes);
