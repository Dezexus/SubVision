import { useEffect, useRef } from 'react';

/** True when the key event targets a text field, where shortcuts must not fire. */
export function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
}

/** Letter shortcut that also works while a non-Latin keyboard layout is on. */
export function isLetterKey(e: KeyboardEvent, letter: string): boolean {
  const key = e.key.toLowerCase();
  return key === letter || (!/^[a-z]$/.test(key) && e.code === `Key${letter.toUpperCase()}`);
}

/**
 * Subscribe to window keydown, skipping events from text fields
 * and everything while a dialog is open. The handler
 * may change every render; the listener is attached once.
 */
export function useGlobalKeydown(handler: (e: KeyboardEvent) => void, enabled = true): void {
  const handlerRef = useRef(handler);
  useEffect(() => {
    handlerRef.current = handler;
  });

  useEffect(() => {
    if (!enabled) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (isEditableTarget(e.target) || document.querySelector('[aria-modal="true"]')) return;
      handlerRef.current(e);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [enabled]);
}
