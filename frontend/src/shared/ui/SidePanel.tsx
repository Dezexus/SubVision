import type { ReactNode } from 'react';
import { cn } from '../lib';

interface SidePanelProps {
  title: string;
  /** Next to the title. */
  aside?: ReactNode;
  actions?: ReactNode;
  footer: ReactNode;
  /** Off when the content scrolls by itself. */
  scroll?: boolean;
  children: ReactNode;
}

/** Frame of a stage's side panel: title, content, and the stage's main action pinned below. */
export const SidePanel = ({ title, aside, actions, footer, scroll = true, children }: SidePanelProps) => (
  <div className="h-full min-h-0 flex flex-col">
    <div className="shrink-0 flex items-center gap-2 min-h-14 px-5 pt-2">
      <h2 className="text-base font-semibold whitespace-nowrap">{title}</h2>
      {aside}
      {actions && <div className="ml-auto flex">{actions}</div>}
    </div>
    <div className={cn('flex-1 min-h-0', scroll ? 'overflow-y-auto px-5 pt-1 pb-5 flex flex-col gap-5' : 'flex flex-col')}>
      {children}
    </div>
    <div className="shrink-0 flex flex-col gap-2.5 px-5 py-4 border-t border-border-main">{footer}</div>
  </div>
);

export const Hint = ({ className, children }: { className?: string; children: ReactNode }) => (
  <p className={cn('text-[13px] leading-snug text-txt-muted', className)}>{children}</p>
);

/** Labelled group of controls. */
export const Field = ({ label, children }: { label: string; children: ReactNode }) => (
  <div className="flex flex-col gap-2">
    <span className="text-sm font-semibold">{label}</span>
    {children}
  </div>
);

interface NoticeProps {
  tone: 'todo' | 'ok';
  icon: ReactNode;
  title: string;
  children: ReactNode;
}

/** What the stage needs from the user, or that it is already done. */
export const Notice = ({ tone, icon, title, children }: NoticeProps) => (
  <div className={cn('flex gap-2.5 p-3 rounded-lg border', tone === 'todo' ? 'border-warn bg-warn/15' : 'border-border-main bg-bg-surface')}>
    <span className={cn('shrink-0 mt-0.5', tone === 'todo' ? 'text-warn' : 'text-ok')}>{icon}</span>
    <div className="min-w-0">
      <p className="text-sm font-semibold break-words">{title}</p>
      <Hint>{children}</Hint>
    </div>
  </div>
);

/** Rarely needed settings, closed by default. */
export const Disclosure = ({ label, children }: { label: string; children: ReactNode }) => (
  <details className="border-t border-border-main pt-3">
    <summary className="text-sm font-semibold text-txt-muted hover:text-txt-main">{label}</summary>
    <div className="flex flex-col gap-5 pt-4">{children}</div>
  </details>
);
