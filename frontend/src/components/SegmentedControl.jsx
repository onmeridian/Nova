import React from 'react';

/** Switch between two to four views. options: [{ value, label, icon }] */
export default function SegmentedControl({ options, value, onChange, label, className = '' }) {
  return (
    <div role="group" aria-label={label} className={`inline-flex gap-0.5 rounded-lg bg-surface-muted p-0.5 ${className}`}>
      {options.map(({ value: optionValue, label: optionLabel, icon: Icon }) => {
        const active = optionValue === value;
        return (
          <button
            key={optionValue}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(optionValue)}
            className={`flex cursor-pointer items-center gap-1.5 whitespace-nowrap rounded-md px-3 py-1.5 text-[13px] font-medium transition-colors ${
              active ? 'bg-surface text-text-primary shadow-sm' : 'text-text-secondary hover:text-text-primary'
            }`}
          >
            {Icon && <Icon size={14} />}
            {optionLabel}
          </button>
        );
      })}
    </div>
  );
}
