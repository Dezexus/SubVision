import type { ReactNode } from 'react';
import { cn } from '../lib';

interface Props<T extends string> {
  label: string;
  value: T;
  options: { value: T; label: string; icon?: ReactNode }[];
  onChange: (value: T) => void;
  disabled?: boolean;
}

/** Row of mutually exclusive options. */
export const Segmented = <T extends string>({ label, value, options, onChange, disabled }: Props<T>) => (
  <div role="radiogroup" aria-label={label} className="grid grid-flow-col auto-cols-fr gap-0.5 p-[3px] rounded-lg bg-bg-main border border-border-main">
    {options.map((option) => {
      const selected = option.value === value;
      return (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={selected}
          disabled={disabled}
          onClick={() => onChange(option.value)}
          className={cn(
            'inline-flex items-center justify-center gap-1.5 min-h-8 px-2 rounded-md text-[13px] font-semibold transition-colors',
            selected ? 'bg-bg-surface text-txt-main ring-1 ring-inset ring-border-strong' : 'text-txt-muted hover:text-txt-main',
          )}
        >
          {option.icon}
          {option.label}
        </button>
      );
    })}
  </div>
);
