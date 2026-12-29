import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const screen = fs.readFileSync(new URL('../src/features/code/ConnectFolder.jsx', import.meta.url), 'utf8');

test('the web never shows a terminal command or a driver key', () => {
  assert.doesNotMatch(screen, /getDriverCommand|Get connect command|12-hour|\.venv/);
});

test('the web points to the desktop app, with the installer when there is one', () => {
  assert.match(screen, /desktop app/);
  assert.match(screen, /downloadUrl\(\)/);
});
