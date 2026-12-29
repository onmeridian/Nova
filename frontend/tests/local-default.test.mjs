import { test } from 'node:test';
import assert from 'node:assert/strict';

for (const name of ['VITE_BACKEND_URL', 'VITE_API_BASE_URL', 'VITE_API_BASE']) delete process.env[name];
const { API_BASE } = await import('../src/config/env.js');

test('with nothing configured the frontend calls the backend on this machine', () => {
  assert.equal(API_BASE, 'http://127.0.0.1:5000');
});
