import React, { useEffect, useState } from 'react';
import NovaMark from './NovaMark';

const LINES = [
  'Fathoming…',
  'Thinking beyond…',
  'Connecting the dots…',
  'Plotting a course…',
  'Cooking something up…',
  'Reading the stars…',
  'Chasing a hunch…',
  'Brewing an answer…',
  'Going down the rabbit hole…',
  'Putting it all together…',
];
const LINE_MS = 2600;

/** Nova's star turning beside a playful line that changes while a reply is on its way. */
export default function ThinkingLine() {
  const [index, setIndex] = useState(() => Math.floor(Math.random() * LINES.length));

  useEffect(() => {
    const timer = setInterval(() => setIndex((i) => (i + 1) % LINES.length), LINE_MS);
    return () => clearInterval(timer);
  }, []);

  return (
    <div className="flex items-center gap-3 py-1" role="status">
      <NovaMark size={20} working className="text-text-primary" />
      {/* Screen readers hear one steady message, not every change */}
      <span className="sr-only">Nova is thinking</span>
      <span key={index} aria-hidden="true" className="thread-in text-sm text-text-secondary">{LINES[index]}</span>
    </div>
  );
}
