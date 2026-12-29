// What differs when this bundle runs inside the Nova desktop app.

export function detectDesktop(env, win) {
  return env?.VITE_NOVA_DESKTOP === '1' && Boolean(win?.__TAURI__);
}

export const isDesktop = () => detectDesktop(import.meta.env, typeof window === 'undefined' ? undefined : window);

/** The browser's right-click menu only helps where text is typed or selected. */
export const keepsNativeMenu = (target, selection) =>
  Boolean(selection || target?.closest?.('input, textarea, [contenteditable="true"], .xterm'));

export const invoke = (name, args) => window.__TAURI__.core.invoke(name, args);

/** Subscribes to an app event; returns a function that unsubscribes. */
export function listen(name, handler) {
  const stop = window.__TAURI__.event.listen(name, (event) => handler(event.payload));
  return () => { stop.then((unlisten) => unlisten()); };
}

export const refreshStore = {
  load: () => invoke('load_refresh_token'),
  save: (token) => invoke('save_refresh_token', { token }),
  // signing out, or being signed out, also disconnects this PC's folders
  clear: async () => {
    await invoke('stop_drivers');
    return invoke('clear_refresh_token');
  },
};

/** Stands in for window.open: the address opens in the system browser, and the caller still gets a window. */
export function externalWindow(openExternal) {
  return (url) => {
    const go = (next) => { if (/^https?:/i.test(String(next))) openExternal(String(next)); };
    const location = { replace: go, assign: go, set href(next) { go(next); } };
    const popup = {
      closed: false,
      opener: null,
      close() { popup.closed = true; },
      focus() {},
      get location() { return location; },
      set location(next) { go(next); },
    };
    if (url) go(url);
    return popup;
  };
}

/** The web address others can open; inside the app the page's own origin is only the app. */
export const webOrigin = (env = import.meta.env, origin = globalThis.window?.location.origin ?? '') => env?.VITE_WEB_URL || origin;

/** Why each session's driver last stopped: it can stop before the screen showing it is up. */
export const driverExits = new Map();
export function watchDriverExits() {
  listen('driver-exit', (exit) => driverExits.set(exit.session_id, exit.message));
}

/** Where the landing page gets the installer. A deployed web shows no button until this is set. */
export const downloadUrl = (env = import.meta.env) =>
  env?.VITE_DESKTOP_DOWNLOAD_URL || '';

/** The page to open after sign-in: one of ours, never another site or the sign-in page itself. */
export const returnPath = (from) =>
  (typeof from === 'string' && /^\/(?![/\\])/.test(from) && !/^\/(login|signup)?([/?#]|$)/.test(from) ? from : null);

export const appLink = (code, state) => `novacode://auth?${new URLSearchParams({ code, state })}`;

export async function serverProblem(fetchImpl, base) {
  try {
    await fetchImpl(`${base}/api/auth/me`);
    return null; // any answer, even "sign in first", means it is there
  } catch {
    return `Can't reach Nova at ${base}. Check that it is running, then try again.`;
  }
}

export async function exchangeCode(fetchImpl, base, code, verifier) {
  const res = await fetchImpl(`${base}/api/auth/desktop/token`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code, verifier }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Sign-in failed. Try again.');
  return data;
}
