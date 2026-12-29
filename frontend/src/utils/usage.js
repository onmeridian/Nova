export function formatBytes(bytes = 0) {
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const step = bytes > 0 ? Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1) : 0;
  const value = bytes / 1024 ** step;
  return `${value >= 100 || step === 0 ? Math.round(value) : Math.round(value * 10) / 10} ${units[step]}`;
}

const shareOf = (used, limit) => (limit > 0 ? Math.min(Math.max(used / limit, 0), 1) : null);

function daily(label, quota) {
  if (!quota) return null;
  const reset = new Date(quota.resets_at || NaN);
  const unlimited = Boolean(quota.is_exempt) || !(quota.limit > 0);
  return {
    label,
    used: String(quota.used ?? 0),
    limit: unlimited ? 'no limit' : `of ${quota.limit}`,
    share: unlimited ? null : shareOf(quota.used ?? 0, quota.limit),
    note: unlimited || Number.isNaN(reset.getTime()) ? '' : `Resets ${reset.toLocaleTimeString(undefined, { weekday: 'short', hour: 'numeric', minute: '2-digit' })}`,
  };
}

/** Turns the server's usage reply into rows to show. */
export function usageRows(usage) {
  return [
    { label: 'Storage', used: formatBytes(usage.usage_bytes), limit: `of ${formatBytes(usage.limit_bytes)}`, share: shareOf(usage.usage_bytes, usage.limit_bytes), note: 'Chats and files' },
    daily('Questions today', usage.daily_queries),
    daily('Files uploaded today', usage.daily_files),
  ].filter(Boolean);
}
