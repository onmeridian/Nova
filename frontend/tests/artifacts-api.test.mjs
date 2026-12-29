import { test } from 'node:test';
import assert from 'node:assert/strict';

globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const calls = [];
let reply;
globalThis.fetch = async (url) => {
  calls.push(String(url));
  return reply();
};
const json = (status, body) => () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const { apiListArtifacts, apiGetArtifact, apiDeleteArtifact } = await import('../src/services/artifacts.api.js');

test('returns the artifacts themselves, not the raw response', async () => {
  reply = json(200, [{ artifact_id: 'f1' }]);
  assert.deepEqual(await apiListArtifacts(), [{ artifact_id: 'f1' }]);
});

test('a refusal becomes a readable error', async () => {
  reply = json(404, { detail: 'Artifact not found' });
  await assert.rejects(apiGetArtifact('nope'), (error) => error.status === 404 && /not found/i.test(error.message));
});

test('an empty reply is fine', async () => {
  reply = () => new Response(null, { status: 204 });
  assert.equal(await apiDeleteArtifact('f1'), null);
});

test('every call goes to the /api path the backend serves', async () => {
  const { apiGetSharedArtifact, apiCreateAgentArtifact } = await import('../src/services/artifacts.api.js');
  reply = json(200, {});
  await apiGetSharedArtifact('token');
  await apiCreateAgentArtifact('a1', {});
  for (const url of calls) assert.match(new URL(url).pathname, /^\/api\/(artifacts|agents)/);
});
