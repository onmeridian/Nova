import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const read = (p) => fs.readFileSync(new URL(`../src/${p}`, import.meta.url), 'utf8');

test('chat and Nova Code keep the main sidebar', () => {
  const layout = read('layouts/DashboardLayout.jsx');
  assert.doesNotMatch(layout, /if \(isChatMode\)/);
  assert.match(layout, /const fills = isCode \|\| isChatMode;/);
  assert.doesNotMatch(read('features/code/CodeApp.jsx'), /fixed inset-0 z-40/);
  assert.doesNotMatch(read('pages/Chat.jsx'), /flex h-screen w-screen overflow-hidden/);
});

test('a new agent starts from a message box, and its first message is sent', () => {
  const app = read('features/code/CodeApp.jsx');
  assert.match(app, /<NewAgent /);
  assert.match(app, /firstMessages\.set\(created\.session_id/);
  assert.match(app, /firstMessages\.delete\(sessionId\)/);
  assert.match(read('features/code/agent/NewAgent.jsx'), /What should the agent work on\?/);
});

test('the Nova Code sidebar repeats nothing from the main one', () => {
  const list = read('features/code/agent/SessionList.jsx');
  assert.doesNotMatch(list, /to="\/chats"/);
  assert.doesNotMatch(list, />More</);
});
