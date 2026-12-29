import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

// Rewind: the dialog's file lists and what it sends, the quoted copy, and the page wiring.
const read = (p) => fs.readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const { rewindSelection, rewindLists } = await import('../src/features/code/rewind.js');
const { initialTimeline, reduceTimeline } = await import('../src/features/code/state/timeline.js');

const plan = { turn_id: 't1', restore: ['a.py', 'b.py'], delete: ['new.py', 'gen.py'], changed_since: ['b.py', 'gen.py'], has_files: true };

test('rewindSelection only sends ticked changed-since paths', () => {
  assert.deepEqual(rewindSelection(plan, new Set()), []);
  assert.deepEqual(rewindSelection(plan, new Set(['b.py', 'a.py', 'other.py'])), ['b.py']);
  assert.deepEqual(rewindSelection(null, new Set(['b.py'])), []);
});

test('rewindLists splits files the user changed from the rest', () => {
  assert.deepEqual(rewindLists(plan), { restore: ['a.py'], remove: ['new.py'], changed: ['b.py', 'gen.py'] });
  assert.deepEqual(rewindLists(null), { restore: [], remove: [], changed: [] });
});

test('opening the dialog again clears the last rewind result', () => {
  const s = reduceTimeline(initialTimeline, { type: 'code.rewound', payload: { turn_id: 't1', error: 'Stop the agent first' } });
  assert.equal(reduceTimeline(s, { type: 'rewind.clear' }).rewind, null);
});

test('the dialog says what a rewind does and does not undo', () => {
  const src = read('src/features/code/RewindDialog.jsx');
  for (const copy of ['Changed since the agent edited them', 'Changes made by commands (installs, generated files) are not undone.',
    'Rewind', 'Cancel', 'role="dialog"', 'aria-modal="true"']) {
    assert.ok(src.includes(copy), copy);
  }
  assert.match(src, /undo cop/i); // unticked files lose their undo copies, and the dialog says so
  assert.match(src, /couldn.t be restored/i);
});

test('user turns offer Rewind to here and mark interrupted turns', () => {
  const src = read('src/features/code/AgentPanel.jsx');
  assert.ok(src.includes('Rewind to here'));
  assert.ok(src.includes('Interrupted — Rewind to undo its file changes'));
  assert.match(src, /draft/);
});

test('rewound fills the message box', () => {
  const src = read('src/features/code/AgentPanel.jsx');
  assert.match(src, /if \(!draft\?\.text \|\| memory\.draft === draft\.n\) return;[\s\S]{0,80}setText\(draft\.text\);\s*\}, \[draft\?\.n\]\)/);
});

test('the page wires rewind, resets on a new epoch and lists recent sessions', () => {
  const src = read('src/features/code/CodeApp.jsx');
  assert.match(src, /onReset: \(\) => \{[^}]*dispatch\(\{ type: 'timeline\.reset' \}\)/);
  assert.match(src, /send\('code\.rewind\.plan', \{ turn_id/);
  assert.match(src, /send\('code\.rewind', \{ turn_id: [^,]+, include_changed/);
  assert.match(src, /listSessions\(\)/);
  assert.ok(src.includes('Recent sessions'));
  assert.match(src, /<RewindDialog/);
});

test('Cancel and Escape always close the dialog, even while a rewind is under way', () => {
  const src = read('src/features/code/RewindDialog.jsx');
  const cancel = src.slice(src.indexOf('ref={cancelRef}'), src.indexOf('>Cancel<'));
  assert.doesNotMatch(cancel, /disabled/);
  assert.doesNotMatch(src, /e\.key === 'Escape' && !working/);
});
