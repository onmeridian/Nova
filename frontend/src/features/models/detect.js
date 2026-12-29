// The Models form's choices and what it ticks after asking the provider what the key can use.

// Choices that are one of the server's providers with an address of their own
const PRESETS = { foundry: 'anthropic', openrouter: 'openai_compatible' };
export const OPENROUTER = 'https://openrouter.ai/api/v1';

export const formProviders = (allowed) => [
  ...allowed, ...Object.keys(PRESETS).filter((choice) => allowed.includes(PRESETS[choice])),
];
export const providerOf = (choice) => PRESETS[choice] || choice;
export const matching = (names, query) => names.filter((n) => n.toLowerCase().includes(query.trim().toLowerCase()));

const NOT_CHAT = /embedding|whisper|tts|dall-e|transcribe|image|realtime|audio|moderation|davinci|babbage/i;

export function preselect(found) {
  const chat = found.filter((name) => !NOT_CHAT.test(name));
  return chat.length <= 8 ? chat : [];
}
