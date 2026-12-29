import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

// /code IDE shell: lazily loaded route, session API module, and the page wires
// the live session client behind the sign-in guard.

const read = (p) => fs.readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('App registers /code and /code/:sessionId as a lazy route', () => {
  const app = read('src/App.jsx');
  assert.match(app, /lazy\(\(\) => import\('\.\/features\/code\/CodeApp'\)\)/);
  assert.match(app, /path="\/code"/);
  assert.match(app, /path="\/code\/:sessionId"/);
  assert.match(app, /<Suspense fallback=\{null\}><CodeApp \/><\/Suspense>/);
});

test('codeApi exposes startSession and getSession on /api/code/sessions', async () => {
  const src = read('src/features/code/codeApi.js');
  assert.match(src, /export async function startSession/);
  assert.match(src, /export async function getSession/);
  assert.match(src, /\/api\/code\/sessions/);

  const calls = [];
  globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  globalThis.fetch = async (url, opts) => {
    calls.push({ url, opts });
    return { ok: true, status: 201, json: async () => ({ session_id: 'cs_9', ws_path: '/api/code/ws/cs_9', protocol: 1 }) };
  };
  const { startSession } = await import('../src/features/code/codeApi.js');
  const out = await startSession('billing', 'act');
  assert.equal(out.session_id, 'cs_9');
  assert.equal(calls[0].opts.method, 'POST');
  assert.deepEqual(JSON.parse(calls[0].opts.body), { workspace: 'billing', mode: 'act' });
});

test('codeApi turns a failed response into an Error with status', async () => {
  globalThis.fetch = async () => ({ ok: false, status: 404, json: async () => ({ detail: 'Not Found' }) });
  const { getSession } = await import('../src/features/code/codeApi.js');
  await assert.rejects(getSession('cs_x'), (err) => err.status === 404);
});

test('CodeApp wires the session client behind the sign-in guard', () => {
  const src = read('src/features/code/CodeApp.jsx');
  assert.match(src, /createSessionClient/);
  assert.match(src, /isAuthenticated/);
  assert.match(src, /Navigate to="\/login"/);
  assert.match(src, /Nova Code/);
  assert.doesNotMatch(src, /<BrandLockup/, 'the main sidebar beside it has the logo');
  assert.match(src, /client\.close\(\)/, 'socket closes when the page unmounts');
  assert.match(src, /err\.status === 404 \|\| err\.status === 401/, 'a missing or refused session stops the socket');
});

test('the Nova sidebar links to Nova Code, and Nova Code links back', () => {
  const layout = read('src/layouts/DashboardLayout.jsx');
  assert.match(layout, /label: 'Nova Code', icon: Code2, href: '\/code'/);
  const app = read('src/features/code/CodeApp.jsx');
  assert.match(app, /<ChatsLink to=\{backTarget\([^>]*aria-label="Back to Nova"/);
});

test('the session view wires the agent panel and folder connection', () => {
  const app = read('src/features/code/CodeApp.jsx');
  assert.match(app, /reduceTimeline/);
  assert.match(app, /<AgentPanel/);
  assert.match(app, /<ConnectFolder/);
  assert.match(app, /'user\.message'/);
  assert.match(app, /'approval\.decision'/);
  assert.match(app, /'run\.cancel'/);
  const panel = read('src/features/code/AgentPanel.jsx');
  assert.match(panel, /Accept/);
  assert.match(panel, /Reject/);
  assert.match(panel, /Stop/);
  const api = read('src/features/code/codeApi.js');
  assert.match(api, /driver-token/);
});


test('CodeApp lays out the IDE and wires files, tabs, terminal and review', () => {
  const src = read('src/features/code/CodeApp.jsx');
  assert.doesNotMatch(src, /Files you open, and edits the agent proposes/, 'the editor placeholder is gone');
  assert.match(src, /<IdeLayout/);
  assert.match(src, /createFsClient/);
  assert.match(src, /if \(files\.handle\(env\)\) return;[\s\S]*dispatch\(env\)/, 'page requests are answered before the timeline sees them');
  assert.match(src, /failAll\('driver_disconnected'\)/);
  assert.match(src, /type: 'fsChanged'/);
  assert.match(src, /type: 'invalidate'/);
  assert.match(src, /tabsToRecheck/);
  assert.match(src, /onReview=/);
  assert.match(src, /key === '`'/, 'Ctrl+` toggles the terminal');
  assert.match(src, /<QuickOpen/);
  const layout = read('src/features/code/layout/IdeLayout.jsx');
  assert.match(layout, /useDefaultLayout\(\{ id: 'nova-code-layout'/);
  const panel = read('src/features/code/AgentPanel.jsx');
  assert.match(panel, />\s*Review\s*</);
  assert.match(panel, /<div className="flex flex-wrap gap-2">/, 'Accept, Reject and Review wrap in a narrow panel');
});

test('every driver (re)connect reloads the tree, even when disconnect and connect land in one render', () => {
  const src = read('src/features/code/CodeApp.jsx');
  assert.match(src, /env\.type === 'welcome' \? env\.payload\?\.state\?\.driver_connected/);
  assert.match(src, /if \(driverNow === true\) setDriverEpoch\(\(n\) => n \+ 1\)/);
  assert.match(src, /\}, \[driverConnected, fs, driverEpoch\]\);/);
});

test('hiding the terminal collapses its panel instead of unmounting it', () => {
  const layout = read('src/features/code/layout/IdeLayout.jsx');
  assert.doesNotMatch(layout, /\{terminalOpen && \(/, 'the terminal stays mounted');
  assert.match(layout, /panelRef=\{terminalPanel\}/);
  assert.match(layout, /terminalPanel\.current\?\.\[terminalOpen \? 'expand' : 'collapse'\]\(\)/);
});


test('listSessions calls GET /api/code/sessions', async () => {
  const calls = [];
  globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  globalThis.fetch = async (url, opts) => {
    calls.push({ url, opts });
    return { ok: true, status: 200, json: async () => ({ sessions: [{ session_id: 'cs_1' }] }) };
  };
  const { listSessions } = await import('../src/features/code/codeApi.js');
  const out = await listSessions();
  assert.deepEqual(out, [{ session_id: 'cs_1' }]);
  assert.match(String(calls[0].url), /\/api\/code\/sessions$/);
  assert.equal(calls[0].opts?.method ?? 'GET', 'GET');
});
