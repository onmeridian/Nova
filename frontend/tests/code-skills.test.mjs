import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const read = (file) => fs.readFileSync(new URL(`../src/${file}`, import.meta.url), 'utf8');
const { readSkillFile } = await import('../src/features/skills/parse.js');
const { loadSkills } = await import('../src/features/skills/load.js');
const { commandMatches, COMMANDS } = await import('../src/features/code/composer/commands.js');

test('a SKILL.md gives its name, description and instructions', () => {
  assert.deepEqual(readSkillFile('---\r\nname: review\r\ndescription: >\r\n  Our\r\n  way\r\n---\r\nRead it.\r\n'),
    { name: 'review', description: 'Our way', instructions: 'Read it.' });
  assert.deepEqual(readSkillFile('just text', 'folder'), { name: 'folder', description: '', instructions: 'just text' });
});

test('skills follow the built-in commands, which keep their names', () => {
  const skills = [{ name: 'review', description: 'mine' }, { name: 'release', description: 'How we release' }];
  const matches = commandMatches('/re', skills);
  assert.deepEqual(matches.map((c) => [c.name, Boolean(c.skill)]), [['/review', false], ['/release', true]]);
  assert.equal(commandMatches('/', []).length, COMMANDS.length);
});

test('project skills win over saved ones, and switched-off ones are left out', async () => {
  const files = { '.claude/skills/review/SKILL.md': '---\ndescription: project\n---\nP' };
  const driver = {
    request: (op, { path }) => {
      if (op === 'read_file') return Promise.resolve({ content: files[path] });
      return path === '.claude/skills' ? Promise.resolve({ entries: Object.keys(files).map((p) => ({ path: p, type: 'file' })) })
        : Promise.reject(new Error('missing'));
    },
  };
  const saved = () => Promise.resolve({ skills: [
    { name: 'review', description: 'account', enabled: true },
    { name: 'off', description: 'x', enabled: false },
    { name: 'mine', description: 'account', enabled: true },
  ] });
  files['.claude/skills/broken/SKILL.md'] = 'no header';
  assert.deepEqual((await loadSkills({ driver, saved })).map((s) => [s.name, s.description]), [
    ['review', 'Project, replaces your saved skill: project'],
    ['broken', 'Not used: it needs a header with a description.'],
    ['mine', 'account'],
  ]);
  assert.deepEqual((await loadSkills({ driver: null, saved: () => Promise.reject(new Error('down')) })), []);
});

test('the built-in library is offered last and listed on the tab', async () => {
  const offered = await loadSkills({
    driver: null,
    saved: () => Promise.resolve({ skills: [{ name: 'docker', description: 'ours', enabled: true }],
      library: [{ name: 'docker', description: 'built in' }, { name: 'code-review', description: 'Review' }] }),
  });
  assert.deepEqual(offered.map((s) => [s.name, s.description]), [['docker', 'ours'], ['code-review', 'Review']]);
  assert.match(read('features/skills/SkillsPanel.jsx'), /Built into Nova/);
});

test('there is a Skills tab, and using a skill shows in the chat', () => {
  assert.match(read('pages/Integrations.jsx'), /SkillsPanel/);
  const panel = read('features/skills/SkillsPanel.jsx');
  for (const part of [/Add skill/, /SKILL\.md/, /role="switch"/, /for good/]) assert.match(panel, part);
  assert.match(read('features/code/AgentPanel.jsx'), /use_skill: \['Used skill'/);
  assert.match(read('features/code/CodeApp.jsx'), /skills=\{skills\}/);
});
