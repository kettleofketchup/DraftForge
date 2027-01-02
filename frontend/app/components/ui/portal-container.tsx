import { createContext, use, useCallback, useState } from 'react';

/** Where overlays open, so they inherit the theme around their trigger. Null is `<body>`. */
export const PortalContainerContext = createContext<HTMLElement | null>(null);

type PortalContainer = Element | DocumentFragment;

export function usePortalContainer(
  explicit?: PortalContainer | null,
): PortalContainer | undefined {
  const inherited = use(PortalContainerContext);
  return explicit ?? inherited ?? undefined;
}

/**
 * Keeps an overlay inside the dialog around its trigger: a dialog's scroll lock
 * blocks the mouse wheel over anything portaled outside it.
 */
export function useDialogPortal(): [
  ref: (node: HTMLElement | null) => void,
  container: HTMLElement | null,
] {
  const [container, setContainer] = useState<HTMLElement | null>(null);
  const ref = useCallback((node: HTMLElement | null) => {
    setContainer(node?.closest<HTMLElement>('[role="dialog"]') ?? null);
  }, []);
  return [ref, container];
}
