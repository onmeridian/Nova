import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

// The Nova notes tab: token savings, the scratchbook editor, digested files and session notes.
const read = (p) => fs.readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const { savings, totals } = await import('../src/features/code/nova/novaSavings.js');

test('savings shows tokens before and after, with the share saved', () => {
  assert.deepEqual(savings({ source_tokens: 31240, digest_tokens: 1880 }),
    { percent: 94, label: '31,240 → 1,880 tokens (94% saved)' });
  assert.deepEqual(savings({ source_tokens: 0, digest_tokens: 0 }), { percent: 0, label: '0 tokens' });
  assert.deepEqual(savings({}), { percent: 0, label: '0 tokens' });
});

test('totals add up every digested file', () => {
  assert.deepEqual(totals([{ source_tokens: 1000, digest_tokens: 100 }, { source_tokens: 3000, digest_tokens: 100 }]),
    { files: 2, source_tokens: 4000, digest_tokens: 200, percent: 95 });
  assert.deepEqual(totals([]), { files: 0, source_tokens: 0, digest_tokens: 0, percent: 0 });
});

test('the panel loads and saves through the three page ops, with its copy', () => {
  const src = read('src/features/code/nova/NovaNotes.jsx');
  for (const op of ["'nova.list'", "'nova.workspace_read'", "'nova.workspace_write'"]) assert.ok(src.includes(op), op);
  assert.ok(src.includes('No documents digested yet. Nova digests a document the first time it reads one.'));
  assert.ok(src.includes('Connect a folder to see its Nova notes.'));
  for (const heading of ['Scratchbook', 'Digested files', 'Session notes']) assert.ok(src.includes(heading), heading);
  assert.match(src, />\s*Save\s*</);
  assert.match(src, /fewer tokens/);
});

test('CodeApp has a Nova notes tab that refreshes after each run', () => {
  const src = read('src/features/code/CodeApp.jsx');
  assert.match(src, /\['nova', 'Nova notes'\]/);
  assert.match(src, /<NovaNotes[^>]*refreshKey=/);
});

test('the agent panel names the nova tools', () => {
  const src = read('src/features/code/AgentPanel.jsx');
  assert.match(src, /nova_read: \['Read digest'/);
  assert.match(src, /nova_note: \['Noted'/);
  assert.match(src, /nova_search/);
});
