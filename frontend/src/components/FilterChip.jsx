import React from 'react';

/** One option in a row of filters. */
export default function FilterChip({ active, children, className = '', ...props }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      className={`cursor-pointer rounded-md border px-2.5 py-1 text-[13px] font-medium transition-colors ${
        active
          ? 'border-text-primary bg-text-primary text-canvas'
          : 'border-border bg-surface text-text-secondary hover:bg-surface-muted hover:text-text-primary'
      } ${className}`}
      {...props}
    >
      {children}
    </button>
  );
}
