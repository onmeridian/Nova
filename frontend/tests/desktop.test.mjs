import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const store = new Map();
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
};

const desktop = await import('../src/desktop/desktop.js');
const http = await import('../src/services/http.js');
const read = (p) => fs.readFileSync(new URL(`../src/${p}`, import.meta.url), 'utf8');

test('only the desktop build inside the app counts as desktop', () => {
  assert.equal(desktop.detectDesktop({ VITE_NOVA_DESKTOP: '1' }, { __TAURI__: {} }), true);
  assert.equal(desktop.detectDesktop({ VITE_NOVA_DESKTOP: '1' }, {}), false);
  assert.equal(desktop.detectDesktop({}, { __TAURI__: {} }), false);
});

test('the web keeps the refresh token in the page', () => {
  http.setTokens('a1', 'r1');
  assert.equal(store.get('meridian_refresh_token'), 'r1');
  http.clearTokens();
  assert.equal(http.getRefreshToken(), null);
});

test('the app keeps the refresh token outside the page and refreshes with it', async () => {
  const saved = ['stored'];
  store.set('meridian_refresh_token', 'left-over');
  await http.setRefreshStore({
    load: async () => saved.at(-1),
    save: async (token) => saved.push(token),
    clear: async () => saved.push(null),
  });
  assert.equal(store.has('meridian_refresh_token'), false);
  let sent;
  globalThis.fetch = async (_url, options) => {
    sent = JSON.parse(options.body).refresh_token;
    return { ok: true, json: async () => ({ access_token: 'a2' }) };
  };
  assert.equal(await http.refreshAccessToken(), true);
  assert.equal(sent, 'stored');
  assert.equal(store.get('meridian_access_token'), 'a2');
  assert.equal(store.has('meridian_refresh_token'), false);
  http.clearTokens();
  assert.equal(saved.at(-1), null);
  await http.setRefreshStore(null);
});

test('sign-in returns only to a page of Nova', () => {
  assert.equal(desktop.returnPath('/desktop-auth?challenge=x&state=y'), '/desktop-auth?challenge=x&state=y');
  assert.equal(desktop.returnPath('/chat/a1?x=1'), '/chat/a1?x=1');
  for (const bad of [undefined, '//evil.example', '/\\evil.example', 'https://evil.example', '/', '/login', '/login?x=1', '/signup']) assert.equal(desktop.returnPath(bad), null, String(bad));
  assert.equal(desktop.appLink('c d', 's&1'), 'novacode://auth?code=c+d&state=s%261');
});

test('an unreachable server is said so, and a refused code too', async () => {
  const down = async () => { throw new TypeError('Failed to fetch'); };
  assert.equal(await desktop.serverProblem(down, 'http://nova'), "Can't reach Nova at http://nova. Check that it is running, then try again.");
  assert.equal(await desktop.serverProblem(async () => ({ status: 401 }), 'http://nova'), null);
  const refused = async () => ({ ok: false, json: async () => ({ detail: 'This sign-in link has expired. Try again.' }) });
  await assert.rejects(desktop.exchangeCode(refused, 'http://nova', 'c', 'v'), /expired/);
});

test('the app shows its own sign-in and folder screens', () => {
  assert.match(read('App.jsx'), /path="\/desktop-auth"/);
  assert.match(read('App.jsx'), /<DesktopHome/);
  assert.match(read('features/code/ConnectFolder.jsx'), /isDesktop\(\)/);
  assert.match(read('pages/Login.jsx'), /returnPath\(location\.state\?\.from\)/);
  assert.match(read('pages/DesktopAuth.jsx'), /Sign in to the Nova desktop app/);
});

const file = (p) => fs.readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('popups open in the system browser and the caller keeps a window to talk to', () => {
  const opened = [];
  const open = desktop.externalWindow((url) => opened.push(url));
  open('https://login.example/a');
  const popup = open('about:blank', '_blank', 'width=1');
  popup.opener = null;
  popup.location.replace('https://login.example/b');
  popup.location.href = 'https://login.example/c';
  popup.location = 'javascript:alert(1)';
  assert.deepEqual(opened, ['https://login.example/a', 'https://login.example/b', 'https://login.example/c']);
  assert.equal(popup.closed, false);
  popup.close();
  assert.equal(popup.closed, true);
});

test('shared links point at the web, not at the app', () => {
  assert.equal(desktop.webOrigin({ VITE_WEB_URL: 'https://nova.example' }, 'http://tauri.localhost'), 'https://nova.example');
  assert.equal(desktop.webOrigin({}, 'https://nova.example'), 'https://nova.example');
  for (const p of ['src/services/artifacts.api.js', 'src/components/PublishAgentModal.jsx']) assert.match(file(p), /webOrigin\(\)/);
});

test('signing out disconnects the folders', async () => {
  const calls = [];
  globalThis.window = { __TAURI__: { core: { invoke: async (name) => { calls.push(name); } } } };
  await desktop.refreshStore.clear();
  delete globalThis.window;
  assert.deepEqual(calls, ['stop_drivers', 'clear_refresh_token']);
});

test('the built-in browser may show local apps, and connecting gives up', () => {
  assert.match(file('src/features/code/DesktopFolder.jsx'), /Couldn't connect the folder/);
});

test('the landing page offers the Windows app only where an installer exists', () => {
  assert.equal(desktop.downloadUrl({ VITE_DESKTOP_DOWNLOAD_URL: 'https://files.example/n.exe' }), 'https://files.example/n.exe');
  assert.equal(desktop.downloadUrl({ DEV: true }), '');
  assert.equal(desktop.downloadUrl({ DEV: false }), '');
  assert.match(file('src/pages/LandingPage.jsx'), /Download for Windows/);
});

test('the app opens with the Nova compass turning, briefly and skippably', () => {
  const splash = file('src/desktop/Splash.jsx');
  assert.match(splash, /NovaCompass/);
  assert.match(splash, /splash-compass/);
  assert.match(splash, /prefers-reduced-motion: reduce/);
  assert.match(splash, /onClick/);
  assert.match(file('src/App.jsx'), /\{inApp && <Splash \/>\}/);
  assert.match(file('src/styles/components.css'), /\.splash-compass/);
});
