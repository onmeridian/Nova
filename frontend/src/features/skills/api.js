// The person's own skills, kept in their Nova account.
import { apiFetch, parseApiErrorDetail } from '../../services/http.js';

async function request(path, options) {
  const res = await apiFetch(path, options);
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(parseApiErrorDetail(data || {}) || `Skills request failed (${res.status})`);
  return data;
}

/** { skills: the person's own, library: the ones built into Nova } */
export async function listSkills() {
  const data = await request('/api/code/skills');
  return { skills: data?.skills || [], library: data?.library || [] };
}

export async function saveSkill(id, skill) {
  return request(id ? `/api/code/skills/${encodeURIComponent(id)}` : '/api/code/skills', { method: id ? 'PUT' : 'POST', body: JSON.stringify(skill) });
}

export async function deleteSkill(id) {
  return request(`/api/code/skills/${encodeURIComponent(id)}`, { method: 'DELETE' });
}
