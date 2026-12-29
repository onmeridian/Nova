import { useEffect, useRef, useState } from 'react';
import { fuzzyFilter } from './fuzzy.js';

// Ctrl+P: type part of a path, Enter opens it, Esc closes.
export default function QuickOpen({ files, onPick, onClose }) {
  const [query, setQuery] = useState('');
  const [index, setIndex] = useState(0);
  const inputRef = useRef(null);
  const results = fuzzyFilter(files, query);

  useEffect(() => { inputRef.current?.focus(); }, []);
  useEffect(() => { setIndex(0); }, [query]);

  function onKeyDown(event) {
    if (event.key === 'Escape') { event.preventDefault(); onClose(); }
    else if (event.key === 'ArrowDown') { event.preventDefault(); setIndex((i) => Math.min(i + 1, results.length - 1)); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); setIndex((i) => Math.max(i - 1, 0)); }
    else if (event.key === 'Enter' && results[index]) { event.preventDefault(); onPick(results[index]); }
  }

  return (
    <div className="fixed inset-0 z-50 flex justify-center bg-black/30 pt-24" onMouseDown={onClose}>
      <div role="dialog" aria-label="Open a file" onMouseDown={(e) => e.stopPropagation()}
        className="h-fit w-[min(560px,90vw)] overflow-hidden rounded-lg border border-border bg-surface shadow-xl">
        <input ref={inputRef} value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={onKeyDown}
          placeholder="Type to find a file" aria-label="File name"
          aria-activedescendant={results[index] ? `qo-${index}` : undefined}
          className="w-full border-b border-border bg-transparent px-3 py-2 text-sm outline-none" />
        <ul role="listbox" aria-label="Matching files" className="max-h-80 overflow-auto py-1 text-xs">
          {results.length === 0 && <li className="px-3 py-2 text-text-muted">No matching files yet. Open folders in the tree to find more.</li>}
          {results.map((path, i) => (
            <li key={path} id={`qo-${i}`} role="option" aria-selected={i === index}
              onMouseEnter={() => setIndex(i)} onClick={() => onPick(path)}
              className={`cursor-pointer truncate px-3 py-1 font-mono ${i === index ? 'bg-canvas' : ''}`}>
              {path}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
