// The skills the message box can offer: the folder's first, then the person's own.
import { readSkillFile } from './parse.js';

const FOLDERS = ['.claude/skills', '.cursor/skills'];

async function projectSkills(driver) {
  const found = [];
  for (const folder of FOLDERS) {
    try {
      const { entries = [] } = await driver.request('list_dir', { path: folder, depth: 2 });
      for (const { path } of entries) {
        const parts = path.split('/');
        if (parts.length !== 4 || parts[3] !== 'SKILL.md') continue;
        const { content = '' } = await driver.request('read_file', { path });
        found.push(readSkillFile(content, parts[2]));
      }
    } catch {
      // no such folder
    }
  }
  return found;
}

// The same limits the server applies, so the menu can say why a skill isn't used.
function problemWith({ name, description, instructions }) {
  if (!/^[a-z0-9-]{1,64}$/.test(name)) return 'its name can use lower-case letters, digits and hyphens.';
  if (!description) return 'it needs a header with a description.';
  if (description.length > 1024) return 'its description is over 1,024 characters.';
  if (!instructions) return 'it has no instructions.';
  if (new TextEncoder().encode(instructions).length > 20 * 1024) return 'its instructions are over 20 KB.';
  return '';
}

/** [{ name, description }] for the menu, one per name, the project's first. */
export async function loadSkills({ driver, saved }) {
  const [project, account] = await Promise.all([
    driver ? projectSkills(driver) : [],
    saved().catch(() => ({})),
  ]);
  const mine = account.skills || [];
  const enabled = mine.filter((s) => s.enabled);
  const offered = new Map();
  const broken = [];
  for (const skill of project) {
    const problem = problemWith(skill);
    if (problem) broken.push({ name: skill.name, description: `Not used: ${problem}` });
    else if (!offered.has(skill.name)) {
      const clash = enabled.some((s) => s.name === skill.name);
      offered.set(skill.name, { name: skill.name, description: clash ? `Project, replaces your saved skill: ${skill.description}` : skill.description });
    }
  }
  for (const skill of [...broken, ...enabled, ...(account.library || [])]) {
    if (!offered.has(skill.name)) offered.set(skill.name, { name: skill.name, description: skill.description });
  }
  return [...offered.values()];
}
