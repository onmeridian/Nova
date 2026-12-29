import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { localUrl } from '../src/features/code/agent/browser/webHost.js';
import { createWebHost } from '../src/features/code/agent/browser/webHost.js';
import { getHost } from '../src/features/code/agent/browser/host.js';

const read = (p) => fs.readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const NOVA = 'http://localhost:5174';

test('addresses on this machine are accepted', () => {
  assert.equal(localUrl('localhost:3000', NOVA), 'http://localhost:3000/');
  assert.equal(localUrl(' http://127.0.0.1:8000/app?x=1 ', NOVA), 'http://127.0.0.1:8000/app?x=1');
  assert.equal(localUrl('https://localhost:8443', NOVA), 'https://localhost:8443/');
});

test('anything else is refused, however it is dressed up', () => {
  for (const text of ['http://localhost.evil.com', 'http://127.0.0.1@evil.com', 'http://evil.com/?http://localhost',
    'javascript:alert(1)', 'file:///c:/x', 'data:text/html,x', 'http://[::1]:3000', 'http://0.0.0.0:3000',
    'http://user:pw@localhost:3000', '', 'not a url at all']) {
    assert.equal(localUrl(text, NOVA), null, text);
  }
});

test("Nova's own address is refused, so a framed page can't reach this one", () => {
  assert.equal(localUrl('localhost:5174/code', NOVA), null);
});

test('the web host opens, goes back and forward', () => {
  const host = createWebHost(NOVA);
  assert.deepEqual(host.capabilities, ['view']);
  assert.equal(host.open('example.com').ok, false);
  host.open('localhost:3000');
  host.open('localhost:3000/b');
  assert.equal(host.back().url, 'http://localhost:3000/');
  assert.equal(host.back().url, 'http://localhost:3000/');
  assert.equal(host.forward().url, 'http://localhost:3000/b');
  assert.equal(host.reload().url, 'http://localhost:3000/b');
  host.back();
  host.open('localhost:3000/c');
  assert.equal(host.forward().url, 'http://localhost:3000/c', 'a new page drops the forward history');
});

test('a desktop app can supply its own browser', () => {
  const desktop = { capabilities: ['view', 'agent_control'] };
  assert.equal(getHost({ novaDesktop: { browser: desktop }, location: { origin: NOVA } }), desktop);
  assert.deepEqual(getHost({ location: { origin: NOVA } }).capabilities, ['view']);
});

test('the page is shown in a sandboxed frame', () => {
  const panel = read('src/features/code/agent/browser/BrowserPanel.jsx');
  assert.match(panel, /sandbox="allow-scripts allow-same-origin allow-forms"/);
  assert.match(panel, /Open in a new tab/);
  assert.match(panel, /rel="noopener noreferrer"/);
});
