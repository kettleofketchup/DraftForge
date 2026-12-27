import { createContext, use } from 'react';

/** Where overlays open, so they inherit the theme around their trigger. Null is `<body>`. */
export const PortalContainerContext = createContext<HTMLElement | null>(null);

type PortalContainer = Element | DocumentFragment;

export function usePortalContainer(
  explicit?: PortalContainer | null,
): PortalContainer | undefined {
  const inherited = use(PortalContainerContext);
  return explicit ?? inherited ?? undefined;
}
