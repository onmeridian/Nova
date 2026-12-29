// Token savings for .nova digests, as the Nova notes tab shows them.

const fmt = (n) => Number(n || 0).toLocaleString('en-US');
const percentSaved = (source, digest) => (source > 0 ? Math.max(0, Math.round((1 - digest / source) * 100)) : 0);

export function savings({ source_tokens: source = 0, digest_tokens: digest = 0 } = {}) {
  if (!source) return { percent: 0, label: '0 tokens' };
  const percent = percentSaved(source, digest);
  return { percent, label: `${fmt(source)} → ${fmt(digest)} tokens (${percent}% saved)` };
}

export function totals(digests = []) {
  const source = digests.reduce((sum, d) => sum + (d.source_tokens || 0), 0);
  const digest = digests.reduce((sum, d) => sum + (d.digest_tokens || 0), 0);
  return { files: digests.length, source_tokens: source, digest_tokens: digest, percent: percentSaved(source, digest) };
}
