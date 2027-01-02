import { useEffect, useRef, type RefObject } from 'react';
import { CLOSING_POPUP } from '~/hooks/useDialogOpener';
import type { ManagedEvent } from './schemas';

const POPUP = '[role="dialog"], [role="alertdialog"], [role="menu"]';

/**
 * When a list change or a closing dialog drops focus to `<body>`, moves it to
 * the next-step control of the row last used, or to the heading without one.
 * Call after `useDialogOpener`, whose own restore goes first.
 */
export function useRowFocusFallback(
  containerRef: RefObject<HTMLElement | null>,
  headingRef: RefObject<HTMLElement | null>,
  events: ManagedEvent[] | undefined,
  dialogOpen: boolean,
): void {
  const last = useRef<{ rowId: string | undefined } | null>(null);

  useEffect(() => {
    const remember = (target: EventTarget | null) => {
      if (!(target instanceof Element)) return;
      if (dialogOpen || target.closest(POPUP)) return;
      const control = target.closest('a, button');
      last.current =
        control && containerRef.current?.contains(control)
          ? {
              rowId:
                control.closest<HTMLElement>('[data-row-id]')?.dataset.rowId,
            }
          : null;
    };
    const onEvent = (event: Event) => remember(event.target);
    document.addEventListener('focusin', onEvent);
    document.addEventListener('pointerdown', onEvent);
    return () => {
      document.removeEventListener('focusin', onEvent);
      document.removeEventListener('pointerdown', onEvent);
    };
  }, [containerRef, dialogOpen]);

  useEffect(() => {
    if (dialogOpen) return;
    const timer = window.setTimeout(() => {
      const active = document.activeElement;
      const lost =
        !active || active === document.body || active.closest(CLOSING_POPUP);
      if (!lost || !last.current) return;
      const { rowId } = last.current;
      const control =
        rowId &&
        containerRef.current?.querySelector<HTMLElement>(
          `[data-row-id="${rowId}"] [data-next-step]`,
        );
      (control || headingRef.current)?.focus({ preventScroll: true });
    }, 0);
    return () => window.clearTimeout(timer);
  }, [containerRef, headingRef, events, dialogOpen]);
}
