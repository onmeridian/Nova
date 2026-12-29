import React from 'react';

const bar = (x, y, width, height = 4, className = 'thumb-ink') => <rect key={`${x}-${y}`} x={x} y={y} width={width} height={height} rx="1" className={className} />;

const SKETCH = {
  document: [bar(60, 18, 44, 6, 'thumb-strong'), bar(60, 34, 80), bar(60, 44, 72), bar(60, 54, 80), bar(60, 64, 50), bar(60, 78, 76), bar(60, 88, 62)],
  report: [bar(40, 18, 50, 6, 'thumb-strong'), bar(48, 62, 16, 30), bar(72, 48, 16, 44), bar(96, 56, 16, 36), bar(120, 34, 16, 58, 'thumb-accent'), bar(40, 94, 104, 1)],
  table: [0, 1, 2, 3].flatMap((row) => [0, 1, 2].map((col) => bar(36 + col * 46, 22 + row * 20, row ? [30, 20, 24][(row + col) % 3] : 34, row ? 4 : 6, row ? 'thumb-ink' : 'thumb-strong'))),
  code: [bar(44, 20, 24, 4, 'thumb-accent'), bar(72, 20, 40), bar(56, 34, 52), bar(56, 48, 20, 4, 'thumb-strong'), bar(80, 48, 48), bar(68, 62, 56), bar(56, 76, 30), bar(44, 90, 14, 4, 'thumb-accent')],
  page: [bar(36, 18, 128, 34, 'thumb-ink'), bar(46, 28, 50, 6, 'thumb-strong'), bar(46, 40, 20, 4, 'thumb-accent'), bar(36, 60, 38, 32), bar(81, 60, 38, 32), bar(126, 60, 38, 32)],
};

/** A small sketch of what an artifact type looks like. */
export default function ArtifactThumb({ type, className = '' }) {
  return (
    <svg viewBox="0 0 200 104" aria-hidden="true" data-type={type} className={`thumb block w-full bg-surface-subtle ${className}`}>
      {(SKETCH[type] || SKETCH.document).map((shape, i) => React.cloneElement(shape, { style: { '--i': i } }))}
    </svg>
  );
}
