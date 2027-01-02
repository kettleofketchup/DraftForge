import type { MouseEvent } from 'react';
import { useCallback, useEffect, useRef } from 'react';

export type PopupKind = 'dialog' | 'menu' | 'listbox';

export interface DialogOpenerProps {
  'aria-haspopup': PopupKind;
  'aria-expanded': boolean;
  onClickCapture: (event: MouseEvent<HTMLElement>) => void;
}

export const CLOSING_POPUP =
  '[data-state="closed"]:is([role="dialog"],[role="alertdialog"],[role="menu"])';

// A menu item unmounts with its menu, so focus goes back to the menu's trigger.
function menuTriggerOf(el: HTMLElement): HTMLElement | null {
  const menu = el.closest('[role="menu"]');
  const triggerId = menu?.getAttribute('aria-labelledby');
  return triggerId ? document.getElementById(triggerId) : null;
}

/**
 * Props for a control that opens a controlled Radix popup it isn't the
 * Trigger of. Prefer a real `DialogTrigger asChild` when the opener can sit
 * inside the dialog root.
 *
 * Radix modal dialogs return focus only to their own Trigger, so without one
 * focus drops to `<body>` on close; this puts it back on the last opener.
 *
 * @example
 * const deleteOpener = useDialogOpener(showDelete);
 * <Button {...deleteOpener()} onClick={() => setShowDelete(true)} />
 * // one dialog, many row openers:
 * <Button {...editOpener(editing?.id === row.id)} onClick={() => setEditing(row)} />
 */
export function useDialogOpener(
  open: boolean,
  kind: PopupKind = 'dialog',
): (expanded?: boolean) => DialogOpenerProps {
  const opener = useRef<HTMLElement | null>(null);
  const wasOpen = useRef(open);

  useEffect(() => {
    const closed = wasOpen.current && !open;
    wasOpen.current = open;
    if (!closed) return;
    const timer = window.setTimeout(() => {
      const el = opener.current;
      if (!el?.isConnected) return;
      const active = document.activeElement;
      if (
        !active ||
        active === document.body ||
        active.closest(CLOSING_POPUP)
      ) {
        el.focus({ preventScroll: true });
      }
    }, 0);
    return () => window.clearTimeout(timer);
  }, [open]);

  const onClickCapture = useCallback((event: MouseEvent<HTMLElement>) => {
    opener.current = menuTriggerOf(event.currentTarget) ?? event.currentTarget;
  }, []);

  return useCallback(
    (expanded: boolean = open): DialogOpenerProps => ({
      'aria-haspopup': kind,
      'aria-expanded': expanded,
      onClickCapture,
    }),
    [open, kind, onClickCapture],
  );
}
