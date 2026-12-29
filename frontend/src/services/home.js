// Where the logo leads: someone signed in stays in the app instead of seeing the landing page.
export const homeFor = (to, signedIn) => (signedIn && to === '/' ? '/dashboard' : to);
