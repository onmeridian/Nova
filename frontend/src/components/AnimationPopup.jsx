import React, { useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { Check } from 'lucide-react';
import Button from './Button';

const HOLD_MS = 4000;

/** Confirms that an agent was created, then moves on to the agent list. */
export default function AnimationPopup({ onComplete, agentName }) {
  // Keep the latest callback without restarting the timer when the parent re-renders
  const completeRef = useRef(onComplete);
  const finishedRef = useRef(false);
  useEffect(() => {
    completeRef.current = onComplete;
  }, [onComplete]);

  const finish = () => {
    if (finishedRef.current) return;
    finishedRef.current = true;
    completeRef.current?.();
  };

  useEffect(() => {
    const timer = setTimeout(finish, HOLD_MS);
    return () => clearTimeout(timer);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return createPortal(
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/40 p-4">
      <div role="dialog" aria-modal="true" aria-labelledby="agent-created-title" className="w-full max-w-sm rounded-2xl border border-border bg-surface p-6 shadow-xl">
        <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-success-light text-success"><Check size={18} /></span>
        <h2 id="agent-created-title" className="mt-4 break-words text-lg">{agentName || 'Your agent'} is ready</h2>
        <p className="mt-1 text-sm text-text-secondary">You can chat with it now, add it to Teams or publish it.</p>
        <Button autoFocus onClick={finish} className="mt-6 w-full">View my agents</Button>
      </div>
    </div>,
    document.body
  );
}
