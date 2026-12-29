import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const picker = fs.readFileSync(new URL('../src/features/models/ModelPicker.jsx', import.meta.url), 'utf8');

test("chat picks models from Nova's own menu, not the browser's dropdown", () => {
  assert.match(picker, /import Menu from/);
  assert.doesNotMatch(picker, /<select/);
  assert.match(picker, /data-model-picker/);
});
