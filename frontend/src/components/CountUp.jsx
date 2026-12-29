import React, { useEffect, useState } from 'react';

const DURATION = 700;
const canAnimate = () => !document.hidden && window.matchMedia('(prefers-reduced-motion: no-preference)').matches;

/** A number that counts up once when it appears. Screen readers get the final value straight away. */
export default function CountUp({ value }) {
  const [progress, setProgress] = useState(() => (canAnimate() ? 0 : 1));

  useEffect(() => {
    if (progress === 1) return undefined;
    let frame = 0;
    const start = performance.now();
    const tick = (now) => {
      const t = Math.min(Math.max((now - start) / DURATION, 0), 1);
      setProgress(1 - (1 - t) ** 3);
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    // Frames pause in a background tab, so make sure the real number always lands
    const done = setTimeout(() => setProgress(1), DURATION + 100);
    return () => {
      cancelAnimationFrame(frame);
      clearTimeout(done);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <>
      <span aria-hidden="true">{Math.round(value * progress)}</span>
      <span className="sr-only">{value}</span>
    </>
  );
}
