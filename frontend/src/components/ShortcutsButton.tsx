import { useEffect, useRef, useState } from 'react';
import { Keyboard } from 'lucide-react';
import { useGlobalKeydown } from '../shared/lib';
import { Button } from '../shared/ui';
import { useTranslation } from '../i18n';

const Key = ({ children }: { children: string }) => (
  <kbd className="inline-block min-w-6 px-1.5 py-0.5 rounded border border-border-strong bg-bg-surface font-mono text-xs text-center">{children}</kbd>
);

/** Header button and the `?` dialog with every keyboard shortcut. */
export const ShortcutsButton = () => {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const closeRef = useRef<HTMLButtonElement>(null);

  useGlobalKeydown((e) => {
    if (e.key === '?') setOpen(true);
  });

  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  const rows: { keys: string[]; text: string }[] = [
    { keys: [t('shortcuts.space')], text: t('shortcuts.play') },
    { keys: ['←', '→'], text: t('shortcuts.step') },
    { keys: ['I', 'O'], text: t('shortcuts.trim') },
    { keys: ['Alt', '[', ']'], text: t('shortcuts.nudgeStart') },
    { keys: ['Ctrl', '[', ']'], text: t('shortcuts.nudgeEnd') },
    { keys: ['S'], text: t('shortcuts.snap') },
    { keys: ['Ctrl', 'Z'], text: t('shortcuts.undo') },
    { keys: ['Ctrl', 'Y'], text: t('shortcuts.redo') },
    { keys: ['Ctrl', t('shortcuts.wheel')], text: t('shortcuts.zoom') },
    { keys: [t('shortcuts.doubleClick')], text: t('shortcuts.addOrRename') },
    { keys: ['?'], text: t('shortcuts.help') },
  ];

  return (
    <>
      <Button variant="ghost" size="sm" icon={<Keyboard size={16} />} onClick={() => setOpen(true)}>
        {t('shortcuts.button')}
      </Button>
      {open && (
        <div
          className="fixed inset-0 z-[60] grid place-items-center p-4 bg-black/60"
          onMouseDown={(e) => e.target === e.currentTarget && setOpen(false)}
        >
          <div role="dialog" aria-modal="true" aria-labelledby="shortcuts-title" className="w-full max-w-lg max-h-full overflow-y-auto p-6 rounded-xl border border-border-strong bg-bg-panel shadow-panel">
            <h2 id="shortcuts-title" className="mb-4 text-lg font-semibold">{t('shortcuts.title')}</h2>
            <dl className="grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-2.5 text-sm">
              {rows.map(({ keys, text }) => (
                <div key={text} className="contents">
                  <dt className="flex gap-1">{keys.map((key) => <Key key={key}>{key}</Key>)}</dt>
                  <dd className="text-txt-muted">{text}</dd>
                </div>
              ))}
            </dl>
            <div className="mt-6 flex justify-end">
              <Button ref={closeRef} variant="secondary" onClick={() => setOpen(false)}>{t('common.close')}</Button>
            </div>
          </div>
        </div>
      )}
    </>
  );
};
