import { test } from 'node:test';
import assert from 'node:assert/strict';
import { MAX_STARS, starMap } from '../src/utils/starMap.js';

const agent = (id, tools = [], roles = 0) => ({ id, name: `Agent ${id}`, _blueprint: { tools, crew_roles: Array(roles).fill({}) } });

test('joins only agents that share a tool', () => {
  const { links } = starMap([agent('a', ['email', 'sql']), agent('b', [{ name: 'email' }]), agent('c', ['charts'])]);
  assert.deepEqual(links.map(({ a, b, shared }) => [a.id, b.id, shared]), [['a', 'b', ['email']]]);
});

test('keeps every star inside the map and reports the ones left out', () => {
  const { stars, hidden } = starMap(Array.from({ length: MAX_STARS + 3 }, (_, i) => agent(String(i), [], i)));
  assert.equal(stars.length, MAX_STARS);
  assert.equal(hidden, 3);
  assert.equal(stars[2].subAgents, 2);
  for (const { x, y } of stars) assert.ok(x > 0 && x < 100 && y >= 20 && y <= 75);
});

test('copes with agents that have no blueprint or name', () => {
  assert.deepEqual(starMap([{ id: 'x' }]).stars[0].tools, []);
  assert.deepEqual(starMap([]), { stars: [], links: [], hidden: 0 });
});
