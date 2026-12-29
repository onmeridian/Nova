import React, { useEffect, useRef } from 'react';

const TICKS = Array.from({ length: 72 }, (_, i) => i);
const REST_ANGLE = 28;

/** One point of the star, split into a lit and a shaded facet. */
function Point({ angle, length, width, lit, shade }) {
  return (
    <g transform={`rotate(${angle})`}>
      <path d={`M0 0 0 ${-length} ${-width} ${-width}Z`} fill={lit} />
      <path d={`M0 0 0 ${-length} ${width} ${-width}Z`} fill={shade} />
    </g>
  );
}

/** Nova's compass as a precision instrument. The violet point turns toward the cursor. */
export default function NovaCompass({ className = '' }) {
  const svgRef = useRef(null);
  const needleRef = useRef(null);
  const dialRef = useRef(null);

  useEffect(() => {
    const canTrack = window.matchMedia('(hover: hover) and (prefers-reduced-motion: no-preference)').matches;
    if (!canTrack) return undefined;
    let angle = REST_ANGLE;
    let frame = 0;
    const onMove = (event) => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const box = svgRef.current?.getBoundingClientRect();
        if (!box || box.bottom < 0) return;
        const dx = event.clientX - (box.left + box.width / 2);
        const dy = event.clientY - (box.top + box.height / 2);
        const target = (Math.atan2(dy, dx) * 180) / Math.PI + 90;
        // Take the short way round
        angle += ((((target - angle) % 360) + 540) % 360) - 180;
        needleRef.current.style.transform = `rotate(${angle}deg)`;
        dialRef.current.style.transform = `rotate(${angle * -0.12}deg)`;
      });
    };
    window.addEventListener('pointermove', onMove, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('pointermove', onMove);
    };
  }, []);

  return (
    <svg ref={svgRef} viewBox="-200 -200 400 400" className={`nova-compass ${className}`} aria-hidden="true">
      <g ref={dialRef} className="compass-turn">
        <circle r="196" className="compass-line" />
        {TICKS.map((i) => (
          <line key={i} y1="-188" y2={i % 18 === 0 ? -166 : i % 6 === 0 ? -174 : -182} transform={`rotate(${i * 5})`} className={i % 6 === 0 ? 'compass-tick-major' : 'compass-line'} />
        ))}
      </g>
      <circle r="132" className="compass-line" />
      <circle r="84" className="compass-line" strokeDasharray="1.5 6" />
      <g className="compass-intro">
      <g ref={needleRef} className="compass-turn" style={{ transform: `rotate(${REST_ANGLE}deg)` }}>
        {[45, 135, 225, 315].map((a) => <Point key={a} angle={a} length={98} width={11} lit="var(--compass-dim-lit)" shade="var(--compass-dim)" />)}
        {[90, 180, 270].map((a) => <Point key={a} angle={a} length={160} width={15} lit="var(--compass-lit)" shade="var(--compass-shade)" />)}
        <Point angle={0} length={160} width={15} lit="var(--color-nova)" shade="var(--color-nova-deep)" />
      </g>
      </g>
      <circle r="9" fill="var(--color-canvas)" />
      <circle r="4" fill="var(--color-core)" />
    </svg>
  );
}
