// ─── Nova Code usage line ────────────────────────────────
// "3,420 tokens · today 41k of 5M": this turn's tokens in full, today's total and the daily limit compact.

const full = new Intl.NumberFormat('en');

/** 999 → "999", 41000 → "41k", 41250 → "41.3k", 1500000 → "1.5M" (at most one decimal, no trailing .0). */
export function compactTokens(n) {
  const value = Math.max(0, Number(n) || 0);
  const [size, unit] = value >= 1e6 ? [1e6, 'M'] : value >= 1e3 ? [1e3, 'k'] : [1, ''];
  if (!unit) return String(Math.round(value));
  return `${String(Math.round((value / size) * 10) / 10)}${unit}`;
}

export function tokensText(n) {
  const value = Math.max(0, Math.round(Number(n) || 0));
  return `${full.format(value)} ${value === 1 ? 'token' : 'tokens'}`;
}

export function formatUsage({ turn_tokens, today_tokens, daily_limit } = {}) {
  return `${tokensText(turn_tokens)} · today ${compactTokens(today_tokens)} of ${compactTokens(daily_limit)}`;
}
