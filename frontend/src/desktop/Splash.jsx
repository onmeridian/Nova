import { useEffect, useState } from 'react';
import NovaCompass from '../components/NovaCompass';

const SHOW_MS = 2000;
const FADE_MS = 350;

/** Shown over the app as it opens: the compass turns, then fades. A click skips it. */
export default function Splash() {
  const [stage, setStage] = useState(() =>
    (window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'gone' : 'shown'));

  useEffect(() => {
    if (stage === 'gone') return undefined;
    const timer = setTimeout(() => setStage(stage === 'shown' ? 'leaving' : 'gone'), stage === 'shown' ? SHOW_MS : FADE_MS);
    return () => clearTimeout(timer);
  }, [stage]);

  if (stage === 'gone') return null;
  return (
    <div
      aria-hidden="true"
      onClick={() => setStage('gone')}
      className={`fixed inset-0 z-[200] flex flex-col items-center justify-center gap-8 bg-canvas transition-opacity duration-300 ${stage === 'leaving' ? 'opacity-0' : 'opacity-100'}`}
    >
      <NovaCompass className="splash-compass w-64" />
      <p className="splash-name text-3xl font-semibold tracking-tight text-text-primary">Nova</p>
    </div>
  );
}
