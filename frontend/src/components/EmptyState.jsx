import React from 'react';

/** Shown in place of a list with nothing in it: what is missing, and what to do next. */
export default function EmptyState({ title, description, action, className = '' }) {
  return (
    <div className={`px-6 py-14 text-center ${className}`}>
      <h3 className="text-[15px]">{title}</h3>
      {description && <p className="mx-auto mt-1 max-w-sm text-sm text-text-secondary">{description}</p>}
      {action && <div className="mt-5 flex justify-center">{action}</div>}
    </div>
  );
}
