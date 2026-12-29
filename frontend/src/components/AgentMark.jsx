import React, { useMemo } from 'react';

const SIZES = { xs: 'h-6 w-6', sm: 'h-8 w-8', md: 'h-10 w-10', lg: 'h-14 w-14' };
const REACH = [4.6, 6.8, 9, 11];
const VALLEY = 2.7;

const at = (radius, turn) => {
  const angle = (turn * Math.PI) / 4;
  return `${(Math.sin(angle) * radius).toFixed(2)} ${(-Math.cos(angle) * radius).toFixed(2)}`;
};

function hash(text) {
  let h = 2166136261;
  for (const char of text) h = Math.imul(h ^ char.codePointAt(0), 16777619);
  // Final mix, so similar names still get clearly different stars
  h = Math.imul(h ^ (h >>> 15), 2246822507);
  h = Math.imul(h ^ (h >>> 13), 3266489909);
  return (h ^ (h >>> 16)) >>> 0;
}

/** Eight compass points: mirrored left to right, lengths and the violet heading come from the name. */
function starFor(name) {
  const seed = hash((name || '?').trim().toLowerCase());
  const half = [0, 1, 2, 3, 4].map((i) => REACH[(seed >>> (i * 2)) & 3]);
  const heading = (seed >>> 12) & 7;
  // The heading always reaches the edge; its mirror follows to keep the balance
  half[heading > 4 ? 8 - heading : heading] = REACH[3];
  const rays = [half[0], half[1], half[2], half[3], half[4], half[3], half[2], half[1]];
  return {
    body: `M${rays.map((r, i) => `${at(r, i)}L${at(VALLEY, i + 0.5)}`).join('L')}Z`,
    heading: `M0 0L${at(VALLEY, heading - 0.5)}L${at(rays[heading], heading)}L${at(VALLEY, heading + 0.5)}Z`,
  };
}

/** The star alone, without a frame. */
export function AgentStar({ name, className = '' }) {
  const star = useMemo(() => starFor(name), [name]);
  return (
    <svg viewBox="-12 -12 24 24" aria-hidden="true" className={`block ${className}`}>
      <path d={star.body} fill="currentColor" />
      <path d={star.heading} fill="var(--color-nova)" />
    </svg>
  );
}

/** An agent's own star, drawn from its name, so the same agent looks the same everywhere. */
export default function AgentMark({ name, size = 'md', className = '' }) {
  return (
    <span aria-hidden="true" className={`agent-mark ${SIZES[size] || SIZES.md} ${className}`}>
      <AgentStar name={name} className="h-[80%] w-[80%]" />
    </span>
  );
}
