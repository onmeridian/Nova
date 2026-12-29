import { apiFetch } from './http.js';

/** This person's tokens, approvals and runs, for the overview page. */
export async function apiGetDashboardSummary() {
  const res = await apiFetch('/api/dashboard/summary');
  if (!res.ok) throw new Error('Your activity could not be loaded.');
  return res.json();
}

/** The runs the overview lists: those that need the person first, each run once. */
export function activityRows(summary, limit = 5) {
  const recent = summary?.recent_activity || {};
  const groups = [
    ['waiting_for_input', 'Needs your approval'],
    ['hung_runs', 'Not responding'],
    ['runs_in_progress', 'Running'],
    ['failed_runs', 'Failed'],
  ];
  const seen = new Set();
  return groups
    .flatMap(([key, status]) => (recent[key] || []).map((run) => ({ ...run, key, status })))
    .filter((run) => !seen.has(run.run_id) && seen.add(run.run_id))
    .slice(0, limit);
}
