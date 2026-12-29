import { createWebHost } from './webHost.js';

/** The browser behind the panel. The desktop app supplies one the agent can also drive. */
export function getHost(win = window) {
  return win.novaDesktop?.browser ?? createWebHost(win.location.origin);
}
