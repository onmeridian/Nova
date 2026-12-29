const ANYTIME = ['What needs doing?', 'What are we solving?', 'Where should we start?', 'What can we take off your plate?', 'Which way are we heading?'];

const PARTS = [
  { from: 5, hello: 'Good morning', questions: ['What’s first today?', 'What should today get done?', 'What’s on the list?'] },
  { from: 12, hello: 'Good afternoon', questions: ['What’s next?', 'What’s left to clear today?', 'What can we wrap up?'] },
  { from: 17, hello: 'Good evening', questions: ['What are we solving tonight?', 'One more thing before you go?', 'What should we finish today?'] },
  { from: 22, hello: 'Working late', questions: ['What can agents finish for you?', 'What’s keeping you up?', 'What can wait, and what can’t?'] },
];

/** First name only, tidied up. Handles "uday gupta", "uday.gupta" and email addresses. */
export function firstName(user) {
  const raw = String(user?.name || user?.username || '').trim().split('@')[0];
  const first = raw.split(/[\s._]+/).filter(Boolean)[0] || '';
  return first.charAt(0).toUpperCase() + first.slice(1);
}

/** Greeting for the hour on the person's own clock. Skips the question shown last time. */
export function greetingFor(user, { hour = new Date().getHours(), last = '', random = Math.random } = {}) {
  // Before 5am still counts as last night
  const part = PARTS.findLast((p) => hour >= p.from) || PARTS[PARTS.length - 1];
  const choices = [...part.questions, ...ANYTIME].filter((q) => q !== last);
  const name = firstName(user);
  return {
    hello: `${part.hello}${name ? `, ${name}` : ''}${part.hello === 'Working late' ? '?' : '.'}`,
    question: choices[Math.floor(random() * choices.length)],
  };
}
