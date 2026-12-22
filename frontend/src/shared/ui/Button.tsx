import React from 'react';
import { cn } from '../lib';
import { Loader2 } from 'lucide-react';

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  /** `primary` is the one main action of a stage: full width and tall. */
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
  size?: 'md' | 'sm';
  isLoading?: boolean;
  icon?: React.ReactNode;
  ref?: React.Ref<HTMLButtonElement>;
}

const VARIANTS = {
  primary: 'w-full min-h-11 bg-brand-500 hover:bg-brand-400 text-brand-ink',
  secondary: 'bg-bg-surface hover:bg-bg-hover text-txt-main border border-border-strong',
  ghost: 'text-txt-muted hover:text-txt-main hover:bg-bg-hover',
  danger: 'bg-danger hover:brightness-110 text-brand-ink',
};

export const Button = ({
  children, className, variant = 'primary', size = 'md', isLoading, icon, disabled, ...props
}: ButtonProps) => (
  <button
    type="button"
    disabled={disabled || isLoading}
    className={cn(
      'inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-lg font-semibold transition-colors',
      size === 'sm' ? 'min-h-[30px] px-2.5 text-[13px]' : 'min-h-9 px-3.5 text-sm',
      VARIANTS[variant],
      (disabled || isLoading) && 'opacity-45 cursor-not-allowed',
      className,
    )}
    {...props}
  >
    {isLoading ? <Loader2 className="animate-spin" size={16} /> : icon}
    {children}
  </button>
);

interface IconButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
  /** Pressed state of a toggle. */
  pressed?: boolean;
  tone?: 'default' | 'danger';
}

/** Icon-only button; `label` is both the tooltip and the accessible name. */
export const IconButton = ({ label, pressed, tone = 'default', className, ...props }: IconButtonProps) => (
  <button
    type="button"
    title={label}
    aria-label={label}
    aria-pressed={pressed}
    className={cn(
      'inline-grid place-items-center w-8 h-8 shrink-0 rounded-md text-txt-muted transition-colors hover:bg-bg-hover hover:text-txt-main disabled:opacity-35 disabled:pointer-events-none',
      pressed && 'bg-brand-500/15 text-brand-500 hover:text-brand-400',
      tone === 'danger' && 'hover:text-danger',
      className,
    )}
    {...props}
  />
);

/** Secondary action written as a text link. */
export const LinkButton = ({ className, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement>) => (
  <button
    type="button"
    className={cn('text-[13px] text-brand-500 hover:text-brand-400 underline underline-offset-[3px] disabled:opacity-45', className)}
    {...props}
  />
);
