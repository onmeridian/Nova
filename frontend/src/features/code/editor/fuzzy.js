// Quick open (Ctrl+P): every typed character must appear in order, case ignored.
// Shorter paths first, then alphabetical; at most MAX_QUICK_OPEN results.
export const MAX_QUICK_OPEN = 50;

function matches(path, query) {
  let i = 0;
  const p = path.toLowerCase();
  for (const ch of query.toLowerCase()) {
    i = p.indexOf(ch, i);
    if (i < 0) return false;
    i += 1;
  }
  return true;
}

export function fuzzyFilter(files, query) {
  const q = String(query || '').trim();
  return [...new Set(files)]
    .filter((path) => matches(path, q))
    .sort((a, b) => a.length - b.length || a.localeCompare(b))
    .slice(0, MAX_QUICK_OPEN);
}
