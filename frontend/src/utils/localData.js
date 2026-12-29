/** Details of one person that this browser keeps. All of it goes when they sign out. */
const PERSONAL_PREFIXES = [
  'meridian_agent_files_',
  'meridian_chat_index_',
  'nova_publish_config_',
  'nova_avatar',
];

export function clearPersonalData(storage = globalThis.localStorage, session = globalThis.sessionStorage) {
  try {
    const keys = Array.from({ length: storage.length }, (_, index) => storage.key(index));
    for (const key of keys) {
      if (key && PERSONAL_PREFIXES.some((prefix) => key.startsWith(prefix))) storage.removeItem(key);
    }
    session?.removeItem('nova_back'); // the last page they had open
  } catch {
    /* storage is blocked: nothing was kept */
  }
}
