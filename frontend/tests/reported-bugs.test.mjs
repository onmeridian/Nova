// Problems from the Nova bug report of 29 December 2026, by issue number
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const store = new Map();
globalThis.localStorage = {
  getItem: (key) => (store.has(key) ? store.get(key) : null),
  setItem: (key, value) => store.set(key, String(value)),
  removeItem: (key) => store.delete(key),
  key: (index) => [...store.keys()][index] ?? null,
  get length() { return store.size; },
};

const http = await import('../src/services/http.js');
const { failedToolResult, getPlanDecisionFromHistory } = await import('../src/utils/planApprovalUtils.js');
const { clearPersonalData } = await import('../src/utils/localData.js');
const { loadsWithoutAsking } = await import('../src/utils/images.js');
const { withoutDuplicateNames } = await import('../src/utils/fileNames.js');
const { findNewConnection } = await import('../src/utils/oauthResult.js');
const { generateEmbedSnippets } = await import('../src/services/publishing.service.js');
const { initialMission, applyMissionEvent, crewRoleStatus, traceLogLine, runFromHistory } = await import('../src/utils/liveTraceModel.js');
const { uniqueTools } = await import('../src/utils/toolList.js');
const { activityRows } = await import('../src/services/dashboard.api.js');
const read = (path) => fs.readFileSync(new URL(`../src/${path}`, import.meta.url), 'utf8');

const signIn = () => http.setTokens('access', 'refresh');
const reply = (status, body = {}) => ({ ok: status < 400, status, json: async () => body });

test('#166 only a refused session signs people out', async () => {
  for (const status of [429, 500, 503]) {
    signIn();
    globalThis.fetch = async () => reply(status);
    assert.equal(await http.refreshAccessToken(), false);
    assert.equal(http.getRefreshToken(), 'refresh', `status ${status} must keep the session`);
  }
  signIn();
  globalThis.fetch = async () => reply(401);
  assert.equal(await http.refreshAccessToken(), false);
  assert.equal(http.getRefreshToken(), null);
});

test('#167 the replaced refresh token is kept, and another tab\'s renewal stands', async () => {
  signIn();
  globalThis.fetch = async () => reply(200, { access_token: 'a2', refresh_token: 'r2' });
  assert.equal(await http.refreshAccessToken(), true);
  assert.equal(http.getRefreshToken(), 'r2');

  globalThis.fetch = async () => {
    http.setTokens('a3', 'r3'); // the other tab was faster
    return reply(401);
  };
  assert.equal(await http.refreshAccessToken(), true);
  assert.equal(http.getRefreshToken(), 'r3');
});

test('#164 signing out ends the session on the server, also with a lapsed access token', async () => {
  const calls = [];
  globalThis.fetch = async (url, options) => {
    const path = new URL(url).pathname;
    calls.push([path, options.headers.Authorization, JSON.parse(options.body).refresh_token]);
    if (path.endsWith('/refresh')) return reply(200, { access_token: 'a2', refresh_token: 'r2' });
    return reply(options.headers.Authorization === 'Bearer a2' ? 200 : 401);
  };
  await http.revokeSession('old', 'r1');
  assert.deepEqual(calls, [
    ['/api/auth/logout', 'Bearer old', 'r1'],
    ['/api/auth/refresh', undefined, 'r1'],
    ['/api/auth/logout', 'Bearer a2', 'r2'],
  ]);
  assert.match(read('context/AuthContext.jsx'), /revokeSession\(access, refresh\)/);
});

test('#169 signing out removes personal details and keeps the look of the app', () => {
  store.clear();
  for (const key of ['meridian_agent_files_a', 'meridian_chat_index_u', 'nova_publish_config_a', 'nova_avatar:x', 'nova_avatar_image:x']) store.set(key, '1');
  store.set('nova_sidebar_collapsed', 'true');
  clearPersonalData(globalThis.localStorage, undefined);
  assert.deepEqual([...store.keys()], ['nova_sidebar_collapsed']);
});

test('#147 pictures from other sites wait for a click', () => {
  const page = 'https://nova.example';
  for (const own of ['/outputs/a.png', 'https://nova.example/a.png', 'data:image/png;base64,AA', 'blob:https://nova.example/1']) {
    assert.equal(loadsWithoutAsking(own, page), true, own);
  }
  for (const other of ['https://evil.example/a.png?d=secret', '//evil.example/a.png', 'http://nova.example/a.png', 'https://nova.example.evil.example/a']) {
    assert.equal(loadsWithoutAsking(other, page), false, other);
  }
});

test('#151 an approved action that failed is reported as failed', () => {
  assert.equal(failedToolResult({ status: 'success' }), null);
  assert.equal(failedToolResult({ response: 'ok' }), null);
  assert.equal(failedToolResult({ status: 'pending_approval' }), null);
  assert.equal(failedToolResult({ status: 'error', error: { message: 'Mailbox full' } }), 'Mailbox full');
  assert.ok(failedToolResult({ status: 'error' }));
});

test('#196 an answer that did not get through approves nothing', () => {
  const plan = { sender: 'ai', approval_type: 'plan' };
  assert.equal(getPlanDecisionFromHistory(0, [plan, { sender: 'user', text: 'Yes', failed: true }]), null);
  assert.equal(getPlanDecisionFromHistory(0, [plan, { sender: 'user', text: 'Yes', failed: true }, { sender: 'user', text: 'No' }]), 'no');
  assert.equal(getPlanDecisionFromHistory(0, [plan, { sender: 'user', text: 'Yes' }]), 'yes');
});

test('#163 only the connection made by this sign-in counts', () => {
  const known = new Set(['first']);
  assert.equal(findNewConnection([{ connection_id: 'first' }], known), null);
  assert.equal(findNewConnection([{ connection_id: 'first' }, { connection_id: 'second' }], known).connection_id, 'second');
  assert.equal(findNewConnection([{ connection_id: 'second' }], known, 'third'), null);
});

test('#216 a file name can be added once', () => {
  const file = (name) => ({ name });
  const { files, duplicates } = withoutDuplicateNames([file('A.pdf'), file('b.pdf'), file('B.pdf')], [file('a.pdf')]);
  assert.deepEqual(files.map((f) => f.name), ['b.pdf']);
  assert.deepEqual(duplicates, ['A.pdf', 'B.pdf']);
});

test('#161 the embed code hands the token to Nova only', () => {
  const { iframeSnippet } = generateEmbedSnippets({
    publishToken: 'pub_live_</script>x', settings: { agentTitle: '"><b>' }, baseUrl: 'https://nova.example',
  });
  assert.equal(iframeSnippet.match(/<\/script>/g).length, 1, 'the token cannot end the script');
  assert.ok(!iframeSnippet.includes('"><b>'));

  const script = iframeSnippet.slice(iframeSnippet.indexOf('<script>') + 8, iframeSnippet.lastIndexOf('</script>'));
  const sent = [];
  let listener;
  const contentWindow = { postMessage: (data, origin) => sent.push([data, origin]) };
  new Function('document', 'window', script)(
    { currentScript: { previousElementSibling: { contentWindow } } },
    { addEventListener: (_, handler) => { listener = handler; } },
  );
  const ready = { type: 'NOVA_EMBED_READY' };
  listener({ source: contentWindow, origin: 'https://evil.example', data: ready });
  listener({ source: {}, origin: 'https://nova.example', data: ready });
  assert.equal(sent.length, 0);
  listener({ source: contentWindow, origin: 'https://nova.example', data: ready });
  assert.deepEqual(sent, [[{ type: 'SET_TOKEN', token: 'pub_live_</script>x' }, 'https://nova.example']]);
});

test('#215 one sidebar carries the shared transition name', () => {
  assert.doesNotMatch(read('features/chats/components/ConversationRail.jsx'), /vt-sidebar/);
  assert.match(read('layouts/DashboardLayout.jsx'), /vt-sidebar/);
});

const after = (...events) => events.reduce(applyMissionEvent, initialMission());

test('#113 the workflow follows the run and ends with it', () => {
  const working = after({ event: 'mission_start', plan_steps: 2 }, { event: 'crew_step_start', role: 'Writer' });
  assert.equal(crewRoleStatus(working, 'writer'), 'running');
  assert.equal(crewRoleStatus(working, 'Checker'), 'queued');
  assert.equal(crewRoleStatus({ ...working, phase: 'waiting' }, 'Writer'), 'waiting');
  assert.equal(crewRoleStatus({ ...working, phase: 'failed' }, 'Writer'), 'failed');
  const finished = { ...applyMissionEvent(working, { event: 'crew_step_complete', role: 'Writer' }), phase: 'done' };
  assert.equal(crewRoleStatus(finished, 'Writer'), 'complete');
  assert.equal(crewRoleStatus(finished, 'Checker'), 'skipped', 'nothing stays queued after the run');
});

test('#113 a reload shows the last run, not a queued one', () => {
  const run = { sender: 'agent', collaboration: { steps: [{ step: 1, role: 'Writer', task: 'Draft' }] } };
  assert.equal(crewRoleStatus(runFromHistory([run, { sender: 'user' }]).mission, 'Writer'), 'complete');
  assert.equal(runFromHistory([{ ...run, hitl_pending: true }]).mission.phase, 'waiting');
  assert.equal(runFromHistory([{ sender: 'agent' }]), null);
});

test('#129 the activity log tells what happened', () => {
  assert.equal(traceLogLine({ event: 'crew_step_start', role: 'Writer', task_preview: 'Draft it' }).text, 'Writer started: Draft it');
  assert.equal(traceLogLine({ event: 'crew_step_complete', role: 'Writer', ok: false }).status, 'error');
  assert.equal(traceLogLine({ event: 'heartbeat' }), null);
});

test('#127 a tool is listed once', () => {
  const tools = [{ capability_id: 'web_search', version: '2' }, { capability_id: 'web_search', version: '1' }, { tool_id: 'web_search' }, 'send_email', {}];
  assert.deepEqual(uniqueTools(tools), [tools[0], 'send_email']);
});

test('#128 the overview lists each run once, those that need the person first', () => {
  const rows = activityRows({ recent_activity: {
    runs_in_progress: [{ run_id: 'a' }, { run_id: 'b' }], waiting_for_input: [{ run_id: 'b' }],
  } });
  assert.deepEqual(rows.map((row) => [row.run_id, row.status]), [['b', 'Needs your approval'], ['a', 'Running']]);
  assert.deepEqual(activityRows(null), []);
});
