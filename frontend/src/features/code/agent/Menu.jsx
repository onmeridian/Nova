import { useRef, useState } from 'react';
import { Check, ChevronDown } from 'lucide-react';

/** A dropdown that looks like the rest of Nova. options: [{ value, label, hint?, group? }] */
export default function Menu({ value, options, onChange, label, icon: Icon, placeholder = 'Choose', up = true, right = false, tone = '', buttonProps = {} }) {
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState(0);
  const button = useRef(null);
  const chosen = options.find((o) => o.value === value);

  const show = () => { setCursor(Math.max(options.findIndex((o) => o.value === value), 0)); setOpen(true); };
  const pick = (option) => { onChange(option.value); setOpen(false); button.current?.focus(); };
  const onKeyDown = (e) => {
    if (!open) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); show(); }
      return;
    }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      setCursor((cursor + (e.key === 'ArrowDown' ? 1 : options.length - 1)) % options.length);
    } else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      if (options[cursor]) pick(options[cursor]);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      setOpen(false);
    } else if (e.key === 'Tab') setOpen(false);
  };

  return (
    <div className="relative min-w-0" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}>
      <button ref={button} type="button" onClick={() => (open ? setOpen(false) : show())} onKeyDown={onKeyDown}
        aria-haspopup="listbox" aria-expanded={open} aria-label={label} title={label} {...buttonProps}
        className={`flex h-8 max-w-52 items-center gap-1.5 rounded-full px-2.5 text-xs hover:bg-surface-muted ${open ? 'bg-surface-muted' : ''} ${tone || 'text-text-secondary'}`}>
        {Icon && <Icon size={14} aria-hidden="true" className="shrink-0" />}
        <span className="truncate">{chosen?.label ?? placeholder}</span>
        <ChevronDown size={12} aria-hidden="true" className="shrink-0 opacity-60" />
      </button>
      {open && (
        <ul role="listbox" aria-label={label}
          className={`absolute z-30 max-h-72 w-64 overflow-y-auto rounded-xl border border-border bg-surface p-1 text-xs shadow-xl ${up ? 'bottom-10' : 'top-10'} ${right ? 'right-0' : 'left-0'}`}>
          {options.map((option, i) => (
            <li key={option.value} role="presentation">
              {option.group && option.group !== options[i - 1]?.group && <p className="px-2 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-wide text-text-muted">{option.group}</p>}
              <button type="button" role="option" aria-selected={option.value === value} tabIndex={-1}
                onMouseDown={(e) => e.preventDefault()} onClick={() => pick(option)} onMouseEnter={() => setCursor(i)}
                className={`flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left ${i === cursor ? 'bg-surface-muted' : ''}`}>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-text-primary">{option.label}</span>
                  {option.hint && <span className="block truncate text-[11px] text-text-muted">{option.hint}</span>}
                </span>
                {option.value === value && <Check size={14} aria-hidden="true" className="shrink-0 text-primary" />}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
