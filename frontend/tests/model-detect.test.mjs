import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { formProviders, matching, preselect, providerOf } from '../src/features/models/detect.js';

test('Claude on Azure AI Foundry has its own choice, saved as an Anthropic connection', () => {
  assert.deepEqual(formProviders(['openai', 'anthropic']), ['openai', 'anthropic', 'foundry']);
  assert.deepEqual(formProviders(['openai']), ['openai']);
  assert.equal(providerOf('foundry'), 'anthropic');
  assert.equal(providerOf('azure_openai'), 'azure_openai');
});

test('found models are ticked for you unless there are too many to take them all', () => {
  assert.deepEqual(preselect(['my-gpt', 'text-embedding-3', 'whisper-1']), ['my-gpt']);
  assert.deepEqual(preselect(Array.from({ length: 30 }, (_, i) => `m${i}`)), []);
});

test('the form finds models itself and only asks for a name when the provider will not say', () => {
  const form = fs.readFileSync(new URL('../src/features/models/AddConnectionDialog.jsx', import.meta.url), 'utf8');
  assert.match(form, /Find my models/);
  assert.match(form, /needs_name/);
  assert.match(form, /\{typing && \(/);
  assert.doesNotMatch(form, /Models, comma separated/);
});

test('OpenRouter is a choice of its own, and long model lists can be searched', () => {
  assert.deepEqual(formProviders(['openai_compatible']), ['openai_compatible', 'openrouter']);
  assert.equal(providerOf('openrouter'), 'openai_compatible');
  assert.deepEqual(matching(['a/claude-x', 'b/gpt'], 'CLAU'), ['a/claude-x']);
  assert.deepEqual(matching(['a', 'b'], ''), ['a', 'b']);
});
