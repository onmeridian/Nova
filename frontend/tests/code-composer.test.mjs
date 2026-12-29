import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { COMMANDS, commandMatches } from '../src/features/code/composer/commands.js';
import { mentionAt, mentionedFiles, rankFiles } from '../src/features/code/composer/mentions.js';

const read = (p) => fs.readFileSync(p, 'utf8');

test('commands are offered only when / starts the message', () => {
  assert.deepEqual(COMMANDS.map((c) => c.name), ['/clear', '/model', '/plan', '/act', '/review', '/compact', '/init', '/help']);
  assert.equal(commandMatches('/').length, COMMANDS.length);
  assert.deepEqual(commandMatches('/co').map((c) => c.name), ['/compact']);
  for (const text of ['', 'say /clear', ' /clear', '/clear now', '/nothing']) assert.deepEqual(commandMatches(text), [], text);
});

test('an @ mention is found at the cursor', () => {
  assert.deepEqual(mentionAt('see @ap', 7), { query: 'ap', start: 4 });
  assert.deepEqual(mentionAt('@', 1), { query: '', start: 0 });
  assert.equal(mentionAt('mail a@b.com', 12), null);
  assert.equal(mentionAt('see @app.js now', 15), null);
});

test('files are ranked by name before path', () => {
  const paths = ['docs/app/readme.md', 'src/myapp.js', 'src/app.js', 'other.txt'];
  assert.deepEqual(rankFiles(paths, 'app'), ['src/app.js', 'src/myapp.js', 'docs/app/readme.md']);
  assert.equal(rankFiles(Array.from({ length: 20 }, (_, i) => `f${i}`), '').length, 8);
});

test('only mentions of known files are attached', () => {
  const paths = ['a.py', 'src/a b.js', 'x.md'];
  assert.deepEqual(mentionedFiles('fix @a.py, then @src/a b.js and @nope and a@x.md', paths), ['a.py', 'src/a b.js']);
  assert.deepEqual(mentionedFiles('@a.pyc', paths), []);
});

test('the panel wires commands, mentions and pasted images', () => {
  const panel = read('src/features/code/AgentPanel.jsx');
  for (const part of [/commandMatches\(/, /mentionAt\(/, /onPaste=/, /onDrop=/, /This model can't read images/]) assert.match(panel, part);
  const app = read('src/features/code/CodeApp.jsx');
  assert.match(app, /uploadImage\(sessionId/);
  assert.match(app, /supports_images/);
});
