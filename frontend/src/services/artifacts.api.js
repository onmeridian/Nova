// ─── Artifacts API Module ──────────────────────────────
import { webOrigin } from '../desktop/desktop.js';
import { API_BASE, apiFetch, getAccessToken, parseApiErrorDetail } from './http.js';

/** Sends a request and returns the parsed reply; throws a readable error when the server refuses. */
async function request(path, options) {
  const res = await apiFetch(path, options);
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    const error = new Error(parseApiErrorDetail(data || {}) || `Artifact request failed (${res.status})`);
    error.status = res.status;
    throw error;
  }
  return data;
}

export const ARTIFACT_TYPES = [
  { value: 'document', label: 'Document' },
  { value: 'report', label: 'Report' },
  { value: 'table', label: 'Table' },
  { value: 'code', label: 'Code' },
  { value: 'page', label: 'Page' },
];

export const ARTIFACT_MODES = [
  { value: 'read_only', label: 'Read-only' },
  { value: 'editable', label: 'Editable' },
];

export async function apiCreateArtifact(payload) {
  return request('/api/artifacts', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function apiCreateAgentArtifact(agentId, payload) {
  return request(`/api/agents/${encodeURIComponent(agentId)}/artifacts`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function apiListArtifacts({ scope = 'mine', artifactType = '' } = {}) {
  const params = new URLSearchParams();
  if (scope) params.set('scope', scope);
  if (artifactType && artifactType !== 'all') params.set('artifact_type', artifactType);
  const qs = params.toString();
  return request(`/api/artifacts${qs ? `?${qs}` : ''}`);
}

export async function apiGetArtifact(artifactId) {
  return request(`/api/artifacts/${encodeURIComponent(artifactId)}`);
}

/**
 * Fetch a published artifact via its independent share link.
 * Works both signed-in (sends JWT so owner permissions compute accurately)
 * and signed-out (public share link view).
 */
export async function apiGetSharedArtifact(shareToken) {
  const token = getAccessToken();
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  const res = await fetch(`${API_BASE.replace(/\/api\/?$/, '')}/api/artifacts/shared/${encodeURIComponent(shareToken)}`, {
    method: 'GET',
    headers,
  });
  if (!res.ok) {
    let message = `Failed to load artifact (${res.status})`;
    try {
      const data = await res.json();
      message = parseApiErrorDetail(data) || message;
    } catch {
      // keep default
    }
    const err = new Error(message);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

export async function apiUpdateArtifact(artifactId, payload) {
  return request(`/api/artifacts/${encodeURIComponent(artifactId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export async function apiUpdateArtifactMode(artifactId, mode) {
  return request(`/api/artifacts/${encodeURIComponent(artifactId)}/mode`, {
    method: 'PATCH',
    body: JSON.stringify({ mode }),
  });
}

export async function apiShareArtifact(artifactId, payload = {}) {
  return request(`/api/artifacts/${encodeURIComponent(artifactId)}/share`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function apiPublishArtifact(artifactId) {
  return request(`/api/artifacts/${encodeURIComponent(artifactId)}/publish`, {
    method: 'POST',
  });
}

export async function apiUnpublishArtifact(artifactId) {
  return request(`/api/artifacts/${encodeURIComponent(artifactId)}/unpublish`, {
    method: 'POST',
  });
}

export async function apiDeleteArtifact(artifactId) {
  return request(`/api/artifacts/${encodeURIComponent(artifactId)}`, {
    method: 'DELETE',
  });
}

export async function apiListArtifactVersions(artifactId) {
  return request(`/api/artifacts/${encodeURIComponent(artifactId)}/versions`);
}

export async function apiGetArtifactVersion(artifactId, version) {
  return request(`/api/artifacts/${encodeURIComponent(artifactId)}/versions/${encodeURIComponent(version)}`);
}

export function buildArtifactShareLink(artifact) {
  if (!artifact) return '';
  if (typeof window !== 'undefined' && artifact.share_token) {
    return `${webOrigin()}/artifacts/shared/${artifact.share_token}`;
  }
  // Only the owner gets the share link; other people copy the page address.
  const page = `/artifacts/${artifact.artifact_id}`;
  return typeof window !== 'undefined' ? `${webOrigin()}${page}` : artifact.share_url || page;
}
