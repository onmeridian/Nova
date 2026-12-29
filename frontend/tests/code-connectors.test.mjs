import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const read = (file) => fs.readFileSync(new URL(`../src/features/code/${file}`, import.meta.url), 'utf8');
const { toggled, usableCount } = await import('../src/features/code/connectors/choice.js');
const { initialTimeline, reduceTimeline } = await import('../src/features/code/state/timeline.js');

test('switching a connector adds or removes just that one', () => {
  assert.deepEqual(toggled(['a'], 'b'), ['a', 'b']);
  assert.deepEqual(toggled(['a', 'b'], 'a'), ['b']);
});

test('the count shows only connectors that can still be used', () => {
  const list = [{ id: 'a', tools: 2 }, { id: 'b', tools: 0 }];
  assert.equal(usableCount(list, ['a', 'b', 'gone']), 1);
});

test('the control says what to do when there is nothing to switch', () => {
  const menu = read('connectors/ConnectorMenu.jsx');
  assert.match(menu, /\/integrations/);
  assert.match(menu, /role="switch"/);
  assert.match(menu, /aren't enabled on this server/);
  assert.match(menu, /disabled=\{running/);
  const api = read('codeApi.js');
  assert.match(api, /\/api\/code\/connectors/);
  assert.match(api, /\/connectors`, \{ method: 'PUT'/);
  assert.match(read('CodeApp.jsx'), /<ConnectorMenu/);
});

test('connector cards keep the connector, action and arguments, live or replayed', () => {
  const events = [
    { type: 'agent.step', seq: 1, id: 'e1', payload: { call_id: 'c1', tool: 'linear__get_issue', args: { id: 'A-1' }, status: 'running', connector: 'Linear', action: 'get_issue' } },
    { type: 'approval.request', seq: 2, id: 'e2', payload: { approval_id: 'a1', kind: 'connector', connector: 'Linear', action: 'create_issue', arguments: { title: 'x' } } },
  ];
  const [tool, card] = events.reduce(reduceTimeline, initialTimeline).items;
  assert.deepEqual([tool.connector, tool.action], ['Linear', 'get_issue']);
  assert.deepEqual([card.connector, card.action, card.arguments], ['Linear', 'create_issue', { title: 'x' }]);
  const panel = read('AgentPanel.jsx');
  assert.match(panel, /approvalKind === 'connector'/);
  assert.match(panel, /JSON\.stringify\(item\.arguments/);
});
