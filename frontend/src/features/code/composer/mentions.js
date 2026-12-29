// @file mentions: finding the one being typed, ranking files, and collecting them on send.

export const MAX_MENTIONS = 5;

/** The mention under the cursor, { query, start }, or null. */
export function mentionAt(input, cursor) {
  const match = /(^|\s)@([^\s@]*)$/.exec(input.slice(0, cursor));
  return match ? { query: match[2], start: cursor - match[2].length - 1 } : null;
}

function score(path, query) {
  const full = path.toLowerCase();
  const name = full.slice(full.lastIndexOf('/') + 1);
  if (name.startsWith(query)) return 0;
  if (name.includes(query)) return 1;
  if (full.includes(query)) return 2;
  let at = 0;
  for (const ch of full) if (ch === query[at]) at += 1;
  return at === query.length ? 3 : -1;
}

export function rankFiles(paths, query, limit = 8) {
  const wanted = query.toLowerCase();
  return paths
    .map((path) => ({ path, rank: score(path, wanted) }))
    .filter((f) => f.rank >= 0)
    .sort((a, b) => a.rank - b.rank || a.path.length - b.path.length || a.path.localeCompare(b.path))
    .slice(0, limit)
    .map((f) => f.path);
}

/** Known files written as @path in the message, in the order they appear. */
export function mentionedFiles(text, paths) {
  const found = [];
  for (const path of paths) {
    const escaped = path.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const match = new RegExp(`(^|\\s)@${escaped}(?=$|\\s|[,;:!?)]|\\.(\\s|$))`).exec(text);
    if (match) found.push({ path, at: match.index });
  }
  return found.sort((a, b) => a.at - b.at).map((f) => f.path);
}
