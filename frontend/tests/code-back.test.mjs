import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { backTarget } from '../src/features/code/backTarget.js';

const read = (p) => fs.readFileSync(p, 'utf8');

test('back goes to the last Nova page, else the overview', () => {
  assert.equal(backTarget(null), '/dashboard');
  assert.equal(backTarget('/catalog'), '/catalog');
  assert.equal(backTarget('/settings?tab=models'), '/settings?tab=models');
  for (const bad of ['/code', '/code/abc', 'https://evil.example/x', '//evil.example', '/\\evil.example', '/login', '']) {
    assert.equal(backTarget(bad), '/dashboard', bad);
  }
  assert.equal(backTarget('/codex'), '/codex');
});

test('Nova Code sits inside the app layout with a back button', () => {
  const app = read('src/App.jsx');
  assert.equal(app.match(/<DashboardLayout><Suspense fallback=\{null\}><CodeApp \/><\/Suspense><\/DashboardLayout>/g)?.length, 2);
  const code = read('src/features/code/CodeApp.jsx');
  assert.match(code, /aria-label="Back to Nova"/);
  assert.match(code, /backTarget\(/);
  assert.doesNotMatch(code, /h-screen/);
});

test('the header names Nova once: arrow, logo, then "Code"', () => {
  const code = read('src/features/code/CodeApp.jsx');
  assert.match(code, /<ArrowLeft size=\{16\} aria-hidden="true" \/>\s*<\/ChatsLink>/);
  // the main sidebar carries the logo: neither view repeats it
  assert.doesNotMatch(code, /<BrandLockup/);
  assert.match(read('src/features/code/agent/SessionList.jsx'), />Nova Code</);
});
