import React from 'react';
import { Check } from 'lucide-react';
import { AgentStar } from './AgentMark';

const TICKS = Array.from({ length: 48 }, (_, i) => i * 7.5);

/** The agent taking shape beside the builder form: its star is drawn from the name as you type. */
export default function AgentPreview({ name, purpose, files }) {
  const title = name.trim();
  const job = purpose.trim();
  const steps = [
    { label: 'Name', done: Boolean(title) },
    { label: 'Job description', done: Boolean(job) },
    { label: files ? `${files} reference ${files === 1 ? 'file' : 'files'}` : 'Reference files (optional)', done: files > 0 },
  ];
  const progress = (Number(Boolean(title)) + Number(Boolean(job))) / 2;

  return (
    <aside aria-label="Preview" className="panel flex flex-col p-6">
      <div className="relative mx-auto my-4 w-full max-w-[220px]">
        <svg viewBox="-110 -110 220 220" aria-hidden="true" className="block w-full">
          <g className="dial-ticks">{TICKS.map((turn, i) => <line key={turn} y1="-104" y2={i % 12 ? -99 : -92} transform={`rotate(${turn})`} className="compass-tick-major" opacity={i % 12 ? 0.45 : 1} />)}</g>
          <circle r="82" className="compass-line" />
          <circle r="82" pathLength="1" transform="rotate(-90)" className="preview-ring" style={{ strokeDashoffset: 1 - progress }} />
        </svg>
        <span className={`absolute inset-0 m-auto h-[46%] w-[46%] transition-opacity duration-300 ${title ? '' : 'opacity-20'}`}>
          <AgentStar key={title} name={title || 'Nova'} className="star-form h-full w-full" />
        </span>
      </div>
      <h2 className="break-words text-center text-lg">{title || 'Unnamed agent'}</h2>
      <p className="mt-1.5 line-clamp-4 text-center text-sm leading-relaxed text-text-secondary">{job || (title ? 'This star is drawn from its name and stays with it everywhere.' : 'Its star is drawn from its name. Start typing to see it form.')}</p>
      <ul className="mt-6 space-y-2.5 border-t border-border-subtle pt-5 text-[13px]">
        {steps.map(({ label, done }) => (
          <li key={label} className={`flex items-center gap-2.5 ${done ? 'text-text-primary' : 'text-text-muted'}`}>
            <span className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-full border ${done ? 'border-text-primary bg-text-primary text-canvas' : 'border-border'}`}>
              {done && <Check size={10} strokeWidth={3} />}
            </span>
            {label}{done && <span className="sr-only"> added</span>}
          </li>
        ))}
      </ul>
    </aside>
  );
}
