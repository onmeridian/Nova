/** Where "← Nova" goes: the last page inside Nova that was not Nova Code, else the overview. */
export const BACK_KEY = 'nova_back';

export function backTarget(stored) {
  const inApp = typeof stored === 'string' && /^\/(?![/\\])/.test(stored);
  if (!inApp || /^\/(code|login)([/?#]|$)/.test(stored)) return '/dashboard';
  return stored;
}
