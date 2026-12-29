/** Splits a selection into new files and names already used (in the list or twice in the selection). */
export function withoutDuplicateNames(selected, existing = []) {
  const used = new Set(existing.map((file) => String(file.name || '').toLowerCase()));
  const files = [];
  const duplicates = [];
  for (const file of selected) {
    const name = file.name.toLowerCase();
    if (used.has(name)) duplicates.push(file.name);
    else files.push(file);
    used.add(name);
  }
  return { files, duplicates };
}
