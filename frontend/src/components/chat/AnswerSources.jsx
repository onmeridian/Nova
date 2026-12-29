import React, { useState } from 'react';
import { FileText, BookOpen, X } from 'lucide-react';

/** Displays document sources used for an answer; clicking a source opens its passage. */
export default function AnswerSources({ sources = [] }) {
  const [activeIndex, setActiveIndex] = useState(null);

  if (!Array.isArray(sources) || sources.length === 0) return null;

  const active = activeIndex !== null ? sources[activeIndex] : null;

  return (
    <div className="mt-2 space-y-2">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="text-[11px] font-semibold text-text-muted mr-1">
          Sources ({sources.length})
        </span>
        {sources.map((src, idx) => {
          const isOpen = activeIndex === idx;
          const isKnowledge = src.source_type === 'knowledge';
          const Icon = isKnowledge ? BookOpen : FileText;
          return (
            <button
              key={`${src.file_id || src.filename}-${idx}`}
              type="button"
              onClick={() => setActiveIndex(isOpen ? null : idx)}
              aria-expanded={isOpen}
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors cursor-pointer ${
                isOpen
                  ? 'border-primary bg-primary-light text-primary'
                  : 'border-border bg-surface text-text-secondary hover:border-primary/50 hover:text-text-primary'
              }`}
              title={src.filename}
            >
              <Icon size={12} className="shrink-0" />
              <span className="max-w-[180px] truncate">{src.filename || 'Document'}</span>
              {src.page != null && (
                <span className="font-mono text-[11px] text-text-muted">p.{src.page}</span>
              )}
            </button>
          );
        })}
      </div>

      {active && (
        <div
          role="region"
          aria-label={`Passage from ${active.filename || 'document'}`}
          className="rounded-xl border border-border bg-surface-subtle/80 p-3 text-xs space-y-2"
        >
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <p className="font-semibold text-text-primary truncate">{active.filename || 'Document'}</p>
              <p className="text-[11px] text-text-muted">
                {active.source_type === 'knowledge' ? 'Agent knowledge' : 'Chat attachment'}
                {active.page != null ? ` · Page ${active.page}` : ''}
                {active.truncated ? ' · Excerpt' : ''}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setActiveIndex(null)}
              aria-label="Close passage"
              className="p-1 rounded-md text-text-muted hover:text-text-primary hover:bg-surface-muted cursor-pointer shrink-0"
            >
              <X size={14} />
            </button>
          </div>
          <pre className="whitespace-pre-wrap break-words font-sans text-xs leading-relaxed text-text-secondary max-h-64 overflow-y-auto rounded-lg bg-surface border border-border p-2.5">
            {active.passage || 'No passage preview available.'}
          </pre>
        </div>
      )}
    </div>
  );
}
