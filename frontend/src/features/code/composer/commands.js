// The / commands of the Nova Code message box.

export const COMMANDS = [
  { name: '/clear', hint: 'Start a fresh session (the folder is connected again)' },
  { name: '/model', hint: 'Choose the model' },
  { name: '/plan', hint: 'Switch to Plan mode' },
  { name: '/act', hint: 'Switch to Act mode' },
  { name: '/review', hint: 'Review the uncommitted changes' },
  { name: '/compact', hint: 'Summarize the earlier conversation' },
  { name: '/init', hint: 'Write NOVA.md for this project' },
  { name: '/help', hint: 'List these commands' },
];

export const REVIEW_PROMPT = 'Review the uncommitted changes in this folder. Do not edit anything.';
export const INIT_PROMPT = 'Write NOVA.md describing this project: layout, how to run and test it, conventions.';

/** The commands, then the skills, matching what is typed; only while the message is just a command. */
export function commandMatches(input, skills = []) {
  if (!input.startsWith('/') || /\s/.test(input)) return [];
  const own = skills
    .map((s) => ({ name: `/${s.name}`, hint: s.description, skill: true }))
    .filter((s) => !COMMANDS.some((c) => c.name === s.name));
  return [...COMMANDS, ...own].filter((c) => c.name.startsWith(input.toLowerCase()));
}
