// Which way /code is laid out: the chat-first agent window, or the IDE.
const KEY = 'nova_code_view';

export function readView(storage = globalThis.localStorage) {
  try {
    return storage.getItem(KEY) === 'ide' ? 'ide' : 'agent';
  } catch {
    return 'agent';
  }
}

export function saveView(view, storage = globalThis.localStorage) {
  try {
    storage.setItem(KEY, view);
  } catch {
    // private windows may refuse storage; the choice just isn't kept
  }
}
