const ACRONYMS = new Set(['hr', 'it', 'qa', 'pr', 'ai', 'seo', 'crm', 'erp']);

/** "hr" → "HR", "customer support" → "Customer support". Empty values read as "General". */
export function areaLabel(value) {
  const text = String(value || '').trim();
  if (!text) return 'General';
  if (ACRONYMS.has(text.toLowerCase())) return text.toUpperCase();
  return text[0].toUpperCase() + text.slice(1);
}
