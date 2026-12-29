import assert from 'node:assert/strict';
import test from 'node:test';
import { apiVerifyEmail } from '../src/services/auth.api.js';
import { buildArtifactShareLink } from '../src/services/artifacts.api.js';

const realFetch = globalThis.fetch;
test.afterEach(() => { globalThis.fetch = realFetch; });

test('apiVerifyEmail POSTs {token, password} to /api/auth/verify-email', async () => {
  let call;
  globalThis.fetch = async (url, options) => {
    call = { url, options };
    return { ok: true, json: async () => ({ message: 'Email confirmed' }) };
  };
  await apiVerifyEmail('tok', 'password-1');
  assert.match(call.url, /\/api\/auth\/verify-email$/);
  assert.deepEqual(JSON.parse(call.options.body), { token: 'tok', password: 'password-1' });
});

test('a wrong password and a dead link can be told apart', async () => {
  for (const status of [400, 403]) {
    globalThis.fetch = async () => ({ ok: false, status, json: async () => ({ detail: 'No' }) });
    await assert.rejects(apiVerifyEmail('t', 'p'), (error) => error.status === status);
  }
});

test('someone without the share token copies the page address', () => {
  globalThis.window = { location: { origin: 'https://nova.test' } };
  assert.equal(buildArtifactShareLink({ artifact_id: 'a1', share_token: '', share_url: '' }), 'https://nova.test/artifacts/a1');
  assert.equal(buildArtifactShareLink({ artifact_id: 'a1', share_token: 's1' }), 'https://nova.test/artifacts/shared/s1');
  delete globalThis.window;
});
