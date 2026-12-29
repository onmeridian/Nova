import { test } from 'node:test';
import assert from 'node:assert/strict';
import { formatBytes, usageRows } from '../src/utils/usage.js';

const usage = { usage_bytes: 250 * 1048576, limit_bytes: 500 * 1048576, daily_queries: { used: 9, limit: 10, resets_at: '2026-12-24T00:00:00Z', is_exempt: false } };

test('shows storage and quotas against their limits', () => {
  const [storage, questions, ...rest] = usageRows(usage);
  assert.deepEqual([storage.used, storage.limit, storage.share], ['250 MB', 'of 500 MB', 0.5]);
  assert.deepEqual([questions.used, questions.limit, questions.share], ['9', 'of 10', 0.9]);
  assert.match(questions.note, /^Resets /);
  assert.equal(rest.length, 0);
});

test('exempt accounts have no limit, and going over never breaks the bar', () => {
  const rows = usageRows({ ...usage, usage_bytes: 900 * 1048576, daily_queries: { used: 40, limit: 10, is_exempt: true } });
  assert.equal(rows[0].share, 1);
  assert.deepEqual([rows[1].limit, rows[1].share, rows[1].note], ['no limit', null, '']);
});

test('formats sizes', () => {
  assert.deepEqual([0, 512, 1536, 5 * 1024 ** 3].map(formatBytes), ['0 B', '512 B', '1.5 KB', '5 GB']);
});
