// Reading a SKILL.md: `key: value` header lines (quoted or indented block values), then the instructions.

export function readSkillFile(text, fallbackName = '') {
  const source = String(text).replace(/\r\n/g, '\n').replace(/^\uFEFF/, '');
  const found = /^---\n([\s\S]*?)\n---[ \t]*(?:\n|$)([\s\S]*)$/.exec(source);
  if (!found) return { name: fallbackName, description: '', instructions: source.trim() };
  const fields = {};
  let key = '';
  for (const line of found[1].split('\n')) {
    if (/^[ \t]/.test(line) && key) { fields[key] = `${fields[key]} ${line.trim()}`.trim(); continue; }
    const at = line.indexOf(':');
    key = at < 0 ? '' : line.slice(0, at).trim().toLowerCase();
    if (!key) continue;
    let value = line.slice(at + 1).trim();
    if (['>', '|', '>-', '|-'].includes(value)) value = '';
    else if (value.length > 1 && value[0] === value.at(-1) && `"'`.includes(value[0])) value = value.slice(1, -1);
    fields[key] = value;
  }
  return { name: fields.name || fallbackName, description: fields.description || '', instructions: found[2].trim() };
}
