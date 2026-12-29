import { test } from 'node:test';
import assert from 'node:assert/strict';

// Avatars are saved on the user profile (server) and cached locally.
const store = new Map();
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
};
const events = [];
globalThis.window = { dispatchEvent: (e) => events.push(e.type) };
const { loadAvatar, saveAvatar, DEFAULT_AVATAR } = await import('../src/utils/avatars.js');

const me = { id: 'u1', email: 'Me@Example.test', name: 'Me' };
const robot = { kind: 'character', id: 'robot' };
const mutant = { kind: 'mutant', seed: 'abc123' };

test('default when nothing is saved', () => {
  store.clear();
  assert.deepEqual(loadAvatar(me), DEFAULT_AVATAR);
});

test('server avatar from the login profile wins (new browser)', () => {
  store.clear();
  localStorage.setItem('meridian_user', JSON.stringify({ ...me, email: 'me@example.test', avatar: robot }));
  assert.deepEqual(loadAvatar(me), robot);
});

test('older local-only choice is still used when the profile has none', () => {
  store.clear();
  localStorage.setItem('meridian_user', JSON.stringify(me));
  localStorage.setItem('nova_avatar:me@example.test', JSON.stringify(mutant));
  assert.deepEqual(loadAvatar(me), mutant);
});

test('saving sends it to the server and updates the cached profile', async () => {
  store.clear();
  localStorage.setItem('meridian_user', JSON.stringify(me));
  const sent = [];
  await saveAvatar(me, robot, async (a) => sent.push(a));
  assert.deepEqual(sent, [robot]);
  assert.deepEqual(JSON.parse(localStorage.getItem('meridian_user')).avatar, robot);
  assert.deepEqual(loadAvatar(me), robot);
  assert.ok(events.includes('nova-avatar-change'));
});

test('a failed server save still shows locally but reports the error', async () => {
  store.clear();
  localStorage.setItem('meridian_user', JSON.stringify(me));
  await assert.rejects(saveAvatar(me, mutant, async () => { throw new Error('offline'); }), /offline/);
  assert.deepEqual(loadAvatar(me), mutant);
});

test("another user's cached profile is ignored", () => {
  store.clear();
  localStorage.setItem('meridian_user', JSON.stringify({ id: 'u2', email: 'other@example.test', avatar: robot }));
  assert.deepEqual(loadAvatar(me), DEFAULT_AVATAR);
});

test('star avatars fit the profile service rules', async () => {
  const { STAR_AVATARS } = await import('../src/utils/avatars.js');
  for (const { id } of STAR_AVATARS) assert.match(id, /^[a-z0-9-]{1,24}$/);
});

const photo = { kind: 'image', src: 'data:image/jpeg;base64,AAAA' };

test('a photo is saved on the server and follows the profile', async () => {
  store.clear();
  localStorage.setItem('meridian_user', JSON.stringify({ ...me, avatar: robot }));
  const sent = [];
  await saveAvatar(me, photo, async (a) => sent.push(a));
  assert.deepEqual(sent, [photo]);
  assert.deepEqual(loadAvatar(me), photo);
  // A newer choice from another device wins once the profile is refreshed
  localStorage.setItem('meridian_user', JSON.stringify({ ...me, avatar: mutant }));
  assert.deepEqual(loadAvatar(me), mutant);
});

test('a photo the server refuses still works on this device until it is replaced', async () => {
  store.clear();
  await assert.rejects(saveAvatar(me, photo, async () => { throw new Error('refused'); }));
  localStorage.setItem('meridian_user', JSON.stringify({ ...me, avatar: robot }));
  assert.deepEqual(loadAvatar(me), photo);
  await saveAvatar(me, robot, async () => {});
  assert.deepEqual(loadAvatar(me), robot);
});

test('a saved photo that is not a real image is ignored', () => {
  store.clear();
  assert.deepEqual(loadAvatar({ ...me, avatar: { kind: 'image', src: 'https://example.test/a.png' } }), DEFAULT_AVATAR);
});
