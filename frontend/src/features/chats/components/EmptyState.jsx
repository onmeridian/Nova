import React from 'react';
import NovaCompass from '../../../components/NovaCompass';
import { SUGGESTIONS } from '../constants';

// Shown when no messages exist yet. Suggestion chips prefill the composer.
export default function EmptyState({ onPick }) {
  return (
    <div className="flex-1 overflow-y-auto custom-scrollbar px-6 py-8">
      <div className="max-w-2xl mx-auto h-full flex flex-col items-center justify-center text-center py-12">
        <NovaCompass className="vt-compass mb-6 w-36 shrink-0" />
        <h2 className="mb-2 text-3xl">What are you working on?</h2>
        <p className="mb-8 max-w-md text-[15px] text-text-secondary">Ask a question, or start from one of these.</p>
        <div className="stagger grid sm:grid-cols-2 gap-2 w-full">
          {SUGGESTIONS.map((s) => (
            <button
              key={s}
              onClick={() => onPick(s)}
              className="text-left px-4 py-3 rounded-xl border border-border bg-surface hover:bg-surface-muted text-sm text-text-secondary hover:text-text-primary transition-all cursor-pointer nova-card"
            >
              {s}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
