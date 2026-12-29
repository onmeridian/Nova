// ─── Rewind dialog helpers ─────────────────────────────
// Pure functions over the server's rewind plan
// { turn_id, restore, delete, changed_since, has_files }.

/** The files the dialog shows: restored, removed, and changed by the user since the agent's edit. */
export function rewindLists(plan) {
  if (!plan) return { restore: [], remove: [], changed: [] };
  const changed = plan.changed_since || [];
  const mine = new Set(changed);
  return {
    restore: (plan.restore || []).filter((p) => !mine.has(p)),
    remove: (plan.delete || []).filter((p) => !mine.has(p)),
    changed,
  };
}

/** include_changed for code.rewind: only the changed-since files the user ticked. */
export function rewindSelection(plan, ticked) {
  return (plan?.changed_since || []).filter((p) => ticked.has(p));
}
