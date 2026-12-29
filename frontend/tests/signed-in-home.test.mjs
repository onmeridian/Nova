import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const read = (file) => fs.readFileSync(new URL(`../src/${file}`, import.meta.url), 'utf8');
const { homeFor } = await import('../src/services/home.js');

test('the logo takes a signed-in person to their overview, not the landing page', () => {
  assert.equal(homeFor('/', true), '/dashboard');
  assert.equal(homeFor('/', false), '/');
  assert.equal(homeFor('/documentation', true), '/documentation');
  assert.match(read('components/BrandLockup.jsx'), /homeFor\(to, isAuthenticated\)/);
});

test('a signed-in person is not offered Log In again', () => {
  const header = read('layouts/MainLayout.jsx');
  assert.match(header, /isAuthenticated/);
  assert.match(header, /Open Nova/);
  assert.match(read('pages/Login.jsx'), /if \(isAuthenticated\) return <Navigate/);
});
