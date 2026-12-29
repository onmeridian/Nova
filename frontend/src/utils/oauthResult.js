// The sign-in window tells Nova's other windows how connecting a service ended.
// A channel reaches only pages of this same site, also when the provider's page
// has cut the link between the window and its opener.
const CHANNEL = 'nova-oauth';

export function announceOAuthResult(result) {
  if (typeof BroadcastChannel === 'undefined') return;
  const channel = new BroadcastChannel(CHANNEL);
  channel.postMessage(result);
  channel.close();
}

/** Calls handler({ provider, status, message, connectionId?, agentId? }); returns a function that stops. */
export function onOAuthResult(provider, handler) {
  if (typeof BroadcastChannel === 'undefined') return () => {};
  const channel = new BroadcastChannel(CHANNEL);
  channel.onmessage = ({ data }) => {
    if (data?.provider === provider) handler(data);
  };
  return () => channel.close();
}

/** The connection a sign-in made: one that did not exist when it started. */
export function findNewConnection(items, knownIds, connectionId = null) {
  if (connectionId) return items.find((item) => item.connection_id === connectionId) || null;
  return items.find((item) => !knownIds.has(item.connection_id)) || null;
}
