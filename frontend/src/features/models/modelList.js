// Pure model-list helpers, shared by the chat composer, Nova Code and Settings.

export const PROVIDER_NAMES = {
  openai: 'OpenAI',
  azure_openai: 'Azure OpenAI',
  anthropic: 'Anthropic',
  openai_compatible: 'OpenAI-compatible',
  ollama: 'Ollama',
};

/** [{ title, models }]: Nova's models first, then the person's own, marked "(your key)". */
export function groupModels(models = []) {
  const nova = models.filter((m) => m.source !== 'own');
  const own = models.filter((m) => m.source === 'own').map((m) => ({ ...m, label: `${m.label} (your key)` }));
  return [
    ...(nova.length ? [{ title: 'Nova', models: nova }] : []),
    ...(own.length ? [{ title: 'Your keys', models: own }] : []),
  ];
}

/** The stored choice while it is still offered, else the fallback, else the first model. */
export function pickDefault(models = [], stored = '', fallback = '') {
  const has = (id) => models.some((m) => m.id === id);
  if (stored && has(stored)) return stored;
  if (fallback && has(fallback)) return fallback;
  return models[0]?.id || '';
}

/** The id to send with a message. A choice that is gone, or not yet listed, is still sent: the server says so. */
export function sentModelId(models = [], stored = '', fallback = '') {
  if (stored && !models.some((m) => m.id === stored)) return stored;
  return pickDefault(models, stored, fallback);
}

const KEY = 'nova_model:';

export function readChoice(thread, storage = globalThis.localStorage) {
  try {
    return storage.getItem(`${KEY}${thread}`) || '';
  } catch {
    return '';
  }
}

export function saveChoice(thread, modelId, storage = globalThis.localStorage) {
  try {
    storage.setItem(`${KEY}${thread}`, modelId);
  } catch {
    /* private window or full storage: the choice just is not remembered */
  }
}
