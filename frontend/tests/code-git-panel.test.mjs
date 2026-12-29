import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

// The Source control panel and its wiring: copy, rules, read-only git diffs, long git ops, tree marks.
const read = (p) => fs.readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const { initialTabs, reduceTabs } = await import('../src/features/code/editor/tabs.js');
const { createFsClient } = await import('../src/features/code/state/fsClient.js');

const panel = () => read('src/features/code/git/SourceControl.jsx');
const app = () => read('src/features/code/CodeApp.jsx');

test('a folder that is not a repository offers Initialize', () => {
  const src = panel();
  assert.match(src, /This folder isn't a git repository/);
  assert.match(src, /'git\.init'/);
  assert.match(src, />\s*Initialize\s*</);
});

test('Commit needs a message and something staged; Push asks first on main/master', () => {
  const src = panel();
  assert.match(src, /disabled=\{[^}]*!message\.trim\(\)[^}]*staged\.length === 0[^}]*\}/);
  assert.match(src, /isProtectedBranch\(/);
  assert.match(src, /window\.confirm\(/);
  assert.match(src, /'git\.push'/);
  assert.match(src, /Generate message/);
  assert.match(src, /Create pull request/);
});

test('git diffs open as read-only diff tabs, one per file and side', () => {
  let s = reduceTabs(initialTabs, { type: 'openGitDiff', path: 'a.py', staged: false, before: 'x', after: 'y' });
  s = reduceTabs(s, { type: 'openGitDiff', path: 'a.py', staged: true, before: 'w', after: 'x' });
  s = reduceTabs(s, { type: 'openGitDiff', path: 'a.py', staged: false, before: 'x', after: 'z' });
  assert.deepEqual(s.tabs.map((t) => t.id), ['git:w:a.py', 'git:s:a.py']);
  const tab = s.tabs[0];
  assert.equal(tab.kind, 'diff');
  assert.equal(tab.git, true);
  assert.equal(tab.approvalId, null);
  assert.equal(tab.after, 'z'); // reopening refreshes it
  assert.equal(s.active, 'git:w:a.py');
  const editor = read('src/features/code/editor/EditorArea.jsx');
  assert.match(editor, /activeTab\.git/); // no Accept/Reject on git diffs
});

test('push and commit are not cut off by the 30 s file timeout', () => {
  const started = [];
  const timers = { setTimeout: (fn, ms) => { started.push(ms); return started.length; }, clearTimeout() {} };
  const client = createFsClient({ send() {}, timers, newId: () => `ui-${started.length}` });
  client.request('git.push');
  client.request('git.commit', { message: 'm' });
  assert.deepEqual(started, []);
  client.request('git.status');
  assert.equal(started.length, 1);
});

test('status refreshes on fs.event, window focus and finished commands', () => {
  const src = app();
  assert.match(src, /refreshGit/);
  assert.match(src, /addEventListener\('focus'/);
  assert.match(src, /env\.type === 'fs\.event'[\s\S]{0,300}refreshGit/);
  assert.match(src, /onCommandDone=\{[^}]*refreshGit/);
  assert.match(src, /code\.commit\.suggestion/);
  assert.match(src, /Source control/);
});

test('the file tree colours changed files', () => {
  const tree = read('src/features/code/explorer/FileTree.jsx');
  assert.match(tree, /marks\?\.get\(node\.path\)/);
  assert.match(tree, /data-git=/);
  assert.match(app(), /treeMarks\(/);
});

test('the commit approval card shows the message and files', () => {
  const src = read('src/features/code/AgentPanel.jsx');
  assert.match(src, /approvalKind === 'commit'/);
  assert.match(src, /Commit these changes\?/);
  assert.match(src, /item\.files/);
  const timeline = read('src/features/code/state/timeline.js');
  assert.match(timeline, /files: Array\.isArray\(p\.files\)/);
});

test('the rewind dialog says commits are not undone', () => {
  assert.match(read('src/features/code/RewindDialog.jsx'), /Commits aren't undone\./);
});

test('switching tabs keeps the draft and never brings back an old generated message', () => {
  const src = panel();
  assert.doesNotMatch(src, /const \[message, setMessage\] = useState/);
  assert.match(src, /message, onMessage/);
  assert.match(src, /suggestion\.n < mountedAt\.current/); // a suggestion from before this mount is ignored
  assert.match(app(), /setCommitMessage\(env\.payload\.text\)/);
});

test('Stage all / Unstage all send "." (no huge command lines); a rename unstages both paths', () => {
  const src = panel();
  assert.match(src, /onToggle=\{stage\} allLabel="Stage all" all=\{\['\.'\]\}/);
  assert.match(src, /onToggle=\{unstage\} allLabel="Unstage all" all=\{\['\.'\]\}/);
  assert.match(src, /file\.origPath \? \[file\.path, file\.origPath\] : \[file\.path\]/);
});

test('switching branch reloads the file tree and open files', () => {
  assert.match(panel(), /onSwitched\(\)/);
  assert.match(app(), /onSwitched=\{\(\) => \{[\s\S]{0,80}refreshAll[\s\S]{0,40}recheckTabs/);
});
