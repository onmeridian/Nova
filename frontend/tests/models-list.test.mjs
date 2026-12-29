import { test } from 'node:test';
import assert from 'node:assert/strict';
import { groupModels, pickDefault, sentModelId, readChoice, saveChoice } from '../src/features/models/modelList.js';

const company = { id: 'nova:azure_openai:gpt', label: 'GPT', source: 'nova' };
const mine = { id: 'own:AB:claude', label: 'claude · Mine', source: 'own' };

test('company models come first and own models say they use your key', () => {
  assert.deepEqual(groupModels([mine, company]), [
    { title: 'Nova', models: [company] },
    { title: 'Your keys', models: [{ ...mine, label: 'claude · Mine (your key)' }] },
  ]);
  assert.deepEqual(groupModels([company]).map((g) => g.title), ['Nova']);
  assert.deepEqual(groupModels([]), []);
});

test('a stored choice that is gone falls back', () => {
  assert.equal(pickDefault([company, mine], mine.id, company.id), mine.id);
  assert.equal(pickDefault([company], mine.id, company.id), company.id);
  assert.equal(pickDefault([company], 'gone', 'also-gone'), company.id);
  assert.equal(pickDefault([], 'gone', ''), '');
});

test('the choice is kept per thread and survives storage that throws', () => {
  const data = new Map();
  const storage = { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: (k) => data.delete(k) };
  saveChoice('t1', mine.id, storage);
  assert.equal(readChoice('t1', storage), mine.id);
  assert.equal(readChoice('t2', storage), '');
  const broken = { getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('blocked'); } };
  assert.doesNotThrow(() => saveChoice('t1', 'x', broken));
  assert.equal(readChoice('t1', broken), '');
});

test('apiRunAgent sends model_id only when one is given', async () => {
  const bodies = [];
  globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  globalThis.fetch = async (url, options) => {
    bodies.push(JSON.parse(options.body));
    return new Response(JSON.stringify({ response: 'ok' }), { status: 200 });
  };
  const { apiRunAgent } = await import('../src/services/agents.api.js');
  await apiRunAgent('a', 'hi', '', null, null, [], null, { modelId: mine.id });
  await apiRunAgent('a', 'hi');
  assert.equal(bodies[0].model_id, mine.id);
  assert.ok(!('model_id' in bodies[1]));
});

test('a stored choice is still sent while the model list is missing', () => {
  assert.equal(sentModelId([], 'own:c:m', ''), 'own:c:m');
  assert.equal(sentModelId([{ id: 'a' }], 'gone', 'a'), 'gone');
  assert.equal(sentModelId([{ id: 'a' }], '', 'a'), 'a');
  assert.equal(sentModelId([], '', ''), '');
});
