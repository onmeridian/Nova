import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

test('the chat warning uses theme colours, so it stays readable in the dark theme', () => {
  const source = fs.readFileSync(new URL('../src/components/MarkdownMessage.jsx', import.meta.url), 'utf8');
  const box = source.slice(source.indexOf('role="alert"'), source.indexOf('msg-md'));
  assert.match(box, /bg-warning\/10/);
  assert.match(box, /text-text-primary/);
  assert.doesNotMatch(box, /amber-/);
});
