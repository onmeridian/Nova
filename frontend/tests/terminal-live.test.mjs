import { test } from 'node:test';
import assert from 'node:assert/strict';
import { agentDelta } from '../src/features/code/terminal/terminal.js';
import { agentCommands, initialTimeline } from '../src/features/code/state/timeline.js';

const block = (output, status = 'running') => ({ callId: 'c1', command: 'npm install', output, status, exitCode: null });

test('a running agent command is in the terminal feed, not only a finished one', () => {
  const items = [{ kind: 'tool', tool: 'run_command', callId: 'c1', status: 'running', args: { command: 'npm install' }, output: 'a\n' }];
  assert.equal(agentCommands({ ...initialTimeline, items })[0].status, 'running');
});

test('only what is new is written: the command once, then each new line, then the end', () => {
  const seen = new Map();
  assert.deepEqual(agentDelta(seen, block('')), { header: true, text: '', ended: false });
  assert.equal(agentDelta(seen, block('')), null);
  assert.deepEqual(agentDelta(seen, block('one\n')), { header: false, text: 'one\n', ended: false });
  assert.deepEqual(agentDelta(seen, block('one\ntwo', 'done')), { header: false, text: 'two\n', ended: true });
  assert.equal(agentDelta(seen, block('one\ntwo', 'done')), null);
});

test('long output that has been trimmed from the front still streams only the new part', () => {
  const seen = new Map();
  const first = Array.from({ length: 60 }, (_, i) => `line ${i}\n`).join('');
  agentDelta(seen, block(first));
  assert.equal(agentDelta(seen, block(`${first.slice(100)}new\n`)).text, 'new\n');
});
