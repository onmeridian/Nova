// The Browser panel in a web page: view only, and only apps running on this machine.
const LOCAL = new Set(['localhost', '127.0.0.1']);

/** The full address if `text` is a local app (and not Nova itself), else null. */
export function localUrl(text, ownOrigin) {
  const typed = String(text || '').trim();
  const full = /^(localhost|127\.0\.0\.1)(:\d+)?([/?#]|$)/i.test(typed) ? `http://${typed}` : typed;
  let url;
  try {
    url = new URL(full);
  } catch {
    return null;
  }
  if (!['http:', 'https:'].includes(url.protocol) || !LOCAL.has(url.hostname) || url.username || url.password) return null;
  // A framed Nova page would share this page's origin and could reach into it.
  if (ownOrigin) {
    const own = new URL(ownOrigin);
    if (url.port === own.port && url.protocol === own.protocol && LOCAL.has(own.hostname)) return null;
  }
  return url.href;
}

export const REFUSED = 'Only apps running on this computer (localhost or 127.0.0.1) can be shown here.';

export function createWebHost(ownOrigin) {
  const history = [];
  let at = -1;
  const here = () => (at < 0 ? { ok: false, message: '' } : { ok: true, url: history[at] });
  return {
    capabilities: ['view'],
    open(text) {
      const url = localUrl(text, ownOrigin);
      if (!url) return { ok: false, message: REFUSED };
      history.splice(at + 1, history.length, url);
      at += 1;
      return here();
    },
    reload: here,
    back() { at = Math.max(at - 1, history.length ? 0 : -1); return here(); },
    forward() { at = Math.min(at + 1, history.length - 1); return here(); },
  };
}
