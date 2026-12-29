// File extension → Monaco language id (syntax colouring only; no language servers yet).
const BY_EXTENSION = {
  py: 'python',
  js: 'javascript', jsx: 'javascript', mjs: 'javascript', cjs: 'javascript',
  ts: 'typescript', tsx: 'typescript',
  json: 'json',
  md: 'markdown', markdown: 'markdown',
  html: 'html', htm: 'html',
  css: 'css',
  yml: 'yaml', yaml: 'yaml',
};

export function languageFor(path) {
  const name = String(path).split('/').pop();
  const dot = name.lastIndexOf('.');
  if (dot <= 0) return 'plaintext';
  return BY_EXTENSION[name.slice(dot + 1).toLowerCase()] || 'plaintext';
}
