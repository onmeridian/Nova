import { apiSaveAvatar } from '../services/auth.api.js';
// User avatar presets and persistence.
// The choice is saved on the user's profile (PUT /api/auth/me/avatar) and cached in
// localStorage, so it shows instantly and follows the user to every browser.

export const AVATAR_EVENT = 'nova-avatar-change';

export const CHARACTER_AVATARS = [
  { id: 'robot', emoji: '🤖', label: 'Robot', bg: ['#6366f1', '#22d3ee'] },
  { id: 'alien', emoji: '👽', label: 'Alien', bg: ['#10b981', '#a3e635'] },
  { id: 'astronaut', emoji: '🧑‍🚀', label: 'Astronaut', bg: ['#1e3a8a', '#7c3aed'] },
  { id: 'ninja', emoji: '🥷', label: 'Ninja', bg: ['#111827', '#ef4444'] },
  { id: 'fox', emoji: '🦊', label: 'Fox', bg: ['#f97316', '#facc15'] },
  { id: 'cat', emoji: '😼', label: 'Cool cat', bg: ['#f472b6', '#a855f7'] },
  { id: 'owl', emoji: '🦉', label: 'Owl', bg: ['#78350f', '#f59e0b'] },
  { id: 'octopus', emoji: '🐙', label: 'Octopus', bg: ['#db2777', '#fb7185'] },
  { id: 'ghost', emoji: '👻', label: 'Ghost', bg: ['#64748b', '#c4b5fd'] },
  { id: 'dragon', emoji: '🐉', label: 'Dragon', bg: ['#065f46', '#34d399'] },
  { id: 'wizard', emoji: '🧙', label: 'Wizard', bg: ['#4c1d95', '#60a5fa'] },
  { id: 'panda', emoji: '🐼', label: 'Panda', bg: ['#0f172a', '#94a3b8'] },
  { id: 'unicorn', emoji: '🦄', label: 'Unicorn', bg: ['#f0abfc', '#67e8f9'] },
  { id: 'tiger', emoji: '🐯', label: 'Tiger', bg: ['#ea580c', '#1f2937'] },
  { id: 'dino', emoji: '🦖', label: 'T-Rex', bg: ['#15803d', '#fde047'] },
  { id: 'frog', emoji: '🐸', label: 'Frog', bg: ['#16a34a', '#86efac'] },
  { id: 'sloth', emoji: '🦥', label: 'Sloth', bg: ['#a16207', '#fde68a'] },
  { id: 'zombie', emoji: '🧟', label: 'Zombie', bg: ['#365314', '#84cc16'] },
  { id: 'vampire', emoji: '🧛', label: 'Vampire', bg: ['#7f1d1d', '#111827'] },
  { id: 'monkey', emoji: '🙈', label: 'Monkey', bg: ['#b45309', '#fcd34d'] },
  { id: 'rocket', emoji: '🚀', label: 'Rocket', bg: ['#0ea5e9', '#6366f1'] },
  { id: 'fire', emoji: '🔥', label: 'On fire', bg: ['#dc2626', '#f59e0b'] },
  { id: 'brain', emoji: '🧠', label: 'Big brain', bg: ['#ec4899', '#8b5cf6'] },
  { id: 'cactus', emoji: '🌵', label: 'Cactus', bg: ['#166534', '#fbbf24'] },
];

/* Saved as characters, so the profile service accepts them as they are */
export const STAR_AVATARS = [
  { id: 'star-classic', label: 'Classic star', bg: '#5b3df5', ink: '#ffffff' },
  { id: 'star-glint', label: 'Glint', bg: '#101013', ink: '#ffd9a0' },
  { id: 'star-comet', label: 'Comet', bg: '#0f766e', ink: '#ffffff' },
  { id: 'star-orbit', label: 'Orbit', bg: '#ffd9a0', ink: '#101013' },
  { id: 'star-bloom', label: 'Bloom', bg: '#b91c1c', ink: '#ffe4e6' },
  { id: 'star-seal', label: 'Medal', bg: '#334155', ink: '#f4f4f6' },
  { id: 'star-pinwheel', label: 'Pinwheel', bg: '#e5dffd', ink: '#4a2ce0' },
  { id: 'star-map', label: 'Star map', bg: '#172554', ink: '#e0e7ff' },
  { id: 'star-pixel', label: 'Pixel star', bg: '#14532d', ink: '#bbf7d0' },
  { id: 'star-echo', label: 'Echo', bg: '#f4f4f6', ink: '#101013' },
  { id: 'star-eclipse', label: 'Sunburst', bg: '#101013', ink: '#f0a94a' },
  { id: 'star-twins', label: 'Twin sparks', bg: '#b45309', ink: '#fffbeb' },
];

export const INITIAL_COLORS = [
  ['#5b3df5', '#7c5cff'],
  ['#334155', '#475569'],
  ['#0f766e', '#14b8a6'],
  ['#15803d', '#22c55e'],
  ['#b45309', '#f59e0b'],
  ['#b91c1c', '#ef4444'],
  ['#0369a1', '#0ea5e9'],
  ['#14171c', '#4a515c'],
];

export const DEFAULT_AVATAR = { kind: 'initials', colors: INITIAL_COLORS[0] };

const keyFor = (user) => `nova_avatar:${(user?.email || user?.id || 'me').toLowerCase()}`;

// Only for photos the server did not accept: they still work in this browser
const imageKeyFor = (user) => `nova_avatar_image:${(user?.email || user?.id || 'me').toLowerCase()}`;
const isImageSrc = (src) => /^data:image\/(jpeg|png|webp);base64,/.test(src || '');

const USER_KEY = 'meridian_user';
const VALID_KINDS = ['initials', 'character', 'mutant', 'image'];
const isValid = (a) => Boolean(a && VALID_KINDS.includes(a.kind) && (a.kind !== 'image' || isImageSrc(a.src)));

function readSavedUser() {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY) || 'null');
  } catch {
    return null;
  }
}

function sameUser(a, b) {
  if (!a || !b) return false;
  if (a.email && b.email) return String(a.email).toLowerCase() === String(b.email).toLowerCase();
  return Boolean(a.id && b.id && a.id === b.id);
}

export function loadAvatar(user) {
  const src = localStorage.getItem(imageKeyFor(user));
  if (isImageSrc(src)) return { kind: 'image', src };
  // 1. The profile from the server (refreshed at login and on every save).
  const saved = readSavedUser();
  if (sameUser(saved, user) && isValid(saved.avatar)) return saved.avatar;
  if (isValid(user?.avatar)) return user.avatar;
  // 2. A choice made before avatars were stored on the server.
  try {
    const parsed = JSON.parse(localStorage.getItem(keyFor(user)) || 'null');
    if (isValid(parsed)) return parsed;
  } catch {
    /* ignore unreadable value */
  }
  return DEFAULT_AVATAR;
}

/** Save locally at once (instant UI), then on the server. Rejects if the server save fails. */
export async function saveAvatar(user, avatar, persist = apiSaveAvatar) {
  localStorage.removeItem(imageKeyFor(user));
  localStorage.setItem(keyFor(user), JSON.stringify(avatar));
  const saved = readSavedUser();
  if (sameUser(saved, user)) localStorage.setItem(USER_KEY, JSON.stringify({ ...saved, avatar }));
  window.dispatchEvent(new CustomEvent(AVATAR_EVENT, { detail: avatar }));
  try {
    await persist(avatar);
  } catch (error) {
    if (avatar.kind === 'image') localStorage.setItem(imageKeyFor(user), avatar.src);
    throw error;
  }
}

export function randomSeed() {
  return Math.random().toString(36).slice(2, 10);
}

export function initialsFor(name) {
  const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return (parts[0] || 'NU').slice(0, 2).toUpperCase();
}
