import React from 'react';

const LONG = 'M12 .5 13.5 10.5 23.5 12 13.5 13.5 12 23.5 10.5 13.5 .5 12 10.5 10.5Z';
const SHORT = 'M12 3.4 13.4 10.6 20.6 12 13.4 13.4 12 20.6 10.6 13.4 3.4 12 10.6 10.6Z';

/** Nova's own mark: the eight-point compass star. The long points are always violet; `working` makes it turn. */
export default function NovaMark({ size = 18, working = false, className = '' }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" className={`shrink-0 ${working ? 'nova-working' : ''} ${className}`}>
      <path d={SHORT} transform="rotate(45 12 12)" fill="currentColor" />
      <path d={LONG} fill="var(--color-nova)" />
    </svg>
  );
}
