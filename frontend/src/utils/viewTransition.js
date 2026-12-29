let settle = null;

/** Called by RouteEffects once the new page is on screen. */
export function routeCommitted() {
  settle?.();
  settle = null;
}

/** True while a page is being carried across by withViewTransition. */
export const inViewTransition = () => settle !== null;

/** Runs a navigation as one continuous movement, where the browser and the person's settings allow it. */
export function withViewTransition(go) {
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!document.startViewTransition || reduced) {
    go();
    return;
  }
  const transition = document.startViewTransition(() => new Promise((resolve) => {
    settle = resolve;
    // Never hold the page if the route does not change
    setTimeout(routeCommitted, 400);
    go();
  }));
  // A second click skips the first movement; that is expected
  transition.ready.catch(() => {});
  transition.finished.catch(() => {});
}
