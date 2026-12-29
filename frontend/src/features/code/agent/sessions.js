// The session list: grouping, names, and which session windows stay open.

/** Each open window holds a live connection, so only the latest few are kept. */
export const MAX_OPEN = 5;

/** Oldest first. `unsaved` sessions are never dropped, even if that means keeping more. */
export function keepOpened(open, id, unsaved = new Set()) {
  if (!id || open.at(-1) === id) return open;
  const next = [...open.filter((other) => other !== id), id];
  for (let n = 0; next.length > MAX_OPEN && n < next.length - 1;) {
    if (unsaved.has(next[n])) n += 1;
    else next.splice(n, 1);
  }
  return next;
}

export const rowTitle = (session) => session.title || session.workspace;

/** The server's times are UTC, sometimes without saying so. */
export function serverDate(value) {
  return new Date(typeof value === 'string' && /T[\d:.]+$/.test(value) ? `${value}Z` : value);
}

export function groupByDay(sessions, now = new Date()) {
  const day = (date) => date.toDateString();
  const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
  const groups = [];
  for (const session of sessions) {
    const when = serverDate(session.last_active);
    const label = day(when) === day(now) ? 'Today' : day(when) === day(yesterday) ? 'Yesterday'
      : when.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
    if (groups.at(-1)?.label !== label) groups.push({ label, sessions: [] });
    groups.at(-1).sessions.push(session);
  }
  return groups;
}

/** The same sessions under the folder they work in, newest folder first. */
export function groupByFolder(sessions) {
  const groups = new Map();
  for (const s of sessions) {
    if (!groups.has(s.workspace)) groups.set(s.workspace, []);
    groups.get(s.workspace).push(s);
  }
  return [...groups].map(([label, list]) => ({ label, sessions: list }));
}

/** One entry per folder among the connected sessions, with how many use it. */
export function foldersOf(connected) {
  const folders = new Map();
  for (const s of connected) {
    const found = folders.get(s.workspace);
    if (found) found.count += 1;
    else folders.set(s.workspace, { ...s, count: 1 });
  }
  return [...folders.values()];
}

export function timeAgo(value, now = new Date()) {
  if (!value) return '';
  const minutes = Math.floor((now - serverDate(value)) / 60000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 24 * 60) return `${Math.floor(minutes / 60)} h ago`;
  return `${Math.floor(minutes / (24 * 60))} d ago`;
}
