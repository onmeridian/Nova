import React from 'react';
import { STAR_AVATARS } from '../utils/avatars';

const at = (r, deg) => {
  const a = (deg * Math.PI) / 180;
  return `${(Math.sin(a) * r).toFixed(2)} ${(-Math.cos(a) * r).toFixed(2)}`;
};
/** Star outline with `n` points, `R` out and `r` in. */
const star = (n, R, r) => `M${Array.from({ length: n * 2 }, (_, i) => at(i % 2 ? r : R, (i * 180) / n)).join('L')}Z`;
const spark = (R) => `M0 ${-R}Q0 0 ${R} 0Q0 0 0 ${R}Q0 0 ${-R} 0Q0 0 0 ${-R}Z`;
const turns = (n) => Array.from({ length: n }, (_, i) => (i * 360) / n);
const FIVE = star(5, 8, 3.7);
const ink = { fill: 'currentColor' };
const line = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.5, strokeLinecap: 'round', strokeLinejoin: 'round' };

/* Badge-like and rounded on purpose: agents own the sharp eight-point compass star. */
const SHAPES = {
  'star-classic': <path d={FIVE} {...ink} stroke="currentColor" strokeWidth="2.6" strokeLinejoin="round" />,
  'star-glint': <path d={spark(11)} {...ink} />,
  'star-comet': <g transform="translate(3 -3)"><path d={star(5, 6, 2.8)} {...ink} stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" /><path d="M-6 4L-12 10M-2 7L-6 11M-8 0L-12 4" {...line} strokeWidth="1.8" /></g>,
  'star-orbit': <><path d={star(5, 6.4, 3)} {...ink} stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" /><ellipse rx="12.5" ry="4.6" transform="rotate(-24)" {...line} strokeWidth="1.3" /></>,
  'star-bloom': turns(5).map((t) => <ellipse key={t} cy="-5.4" rx="3.5" ry="5" transform={`rotate(${t})`} {...ink} />),
  'star-seal': <><circle r="11" {...ink} /><path d={star(5, 6.2, 2.9)} fill="var(--badge)" stroke="var(--badge)" strokeWidth="1.6" strokeLinejoin="round" /></>,
  'star-pinwheel': turns(6).map((t) => <path key={t} d="M0 0Q-1 -8 5.5 -9.5Q5 -3.5 0 0Z" transform={`rotate(${t})`} {...ink} />),
  'star-map': <><path d="M-9 4L-3 -6L3 0L9 -7M3 0L6 8" {...line} strokeWidth="1.1" />{[[-9, 4, 1.8], [-3, -6, 2.4], [3, 0, 2], [9, -7, 1.6], [6, 8, 2.2]].map(([x, y, r]) => <circle key={x} cx={x} cy={y} r={r} {...ink} />)}</>,
  'star-pixel': [[0, 0], [0, -1], [0, -2], [0, -3], [0, 1], [0, 2], [0, 3], [-1, 0], [-2, 0], [-3, 0], [1, 0], [2, 0], [3, 0], [-1, -1], [1, -1], [-1, 1], [1, 1]].map(([x, y]) => <rect key={`${x},${y}`} x={x * 3.4 - 1.5} y={y * 3.4 - 1.5} width="3" height="3" {...ink} />),
  'star-echo': <><path d={star(5, 11, 5.2)} {...line} /><path d={star(5, 5, 2.4)} {...ink} /></>,
  'star-eclipse': <><circle r="6" {...line} strokeWidth="2.4" />{turns(8).map((t) => <path key={t} d="M0 -9V-11" transform={`rotate(${t})`} {...line} strokeWidth="1.8" />)}</>,
  'star-twins': <><path d={spark(8)} transform="translate(-3 2)" {...ink} /><path d={spark(5)} transform="translate(6 -6)" {...ink} /></>,
};

/** A person's star badge. */
export default function StarAvatar({ id, size = 32 }) {
  const { bg, ink: colour } = STAR_AVATARS.find((s) => s.id === id) || STAR_AVATARS[0];
  return (
    <span className="block shrink-0 overflow-hidden rounded-full" style={{ width: size, height: size, background: bg, color: colour, '--badge': bg }}>
      <svg viewBox="-18 -18 36 36" width={size} height={size} aria-hidden="true" className="block">{SHAPES[id] || SHAPES['star-classic']}</svg>
    </span>
  );
}
