import { API_BASE } from '../config/env.js';

/**
 * Whether a picture in an answer may load by itself. A picture address can carry
 * private text to whoever owns the site, so other sites load only on a click.
 */
export function loadsWithoutAsking(src, page = globalThis.location?.origin || 'http://localhost') {
  try {
    const url = new URL(src, page);
    if (url.protocol === 'data:' || url.protocol === 'blob:') return true;
    return url.origin === page || url.origin === new URL(API_BASE || '/', page).origin;
  } catch {
    return false;
  }
}

export function imageSite(src) {
  try {
    return new URL(src).hostname;
  } catch {
    return 'another site';
  }
}
