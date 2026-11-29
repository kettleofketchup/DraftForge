/** Minimum gap between the hover card and the viewport edge. */
export const VIEWPORT_MARGIN = 8;
/** Gap between the anchor and the hover card. */
export const ANCHOR_GAP = 4;

export interface AnchorRect {
  top: number;
  bottom: number;
  left: number;
  width: number;
}

export interface Viewport {
  width: number;
  height: number;
}

export interface HoverCardPlacement {
  top: number;
  left: number;
  width: number;
}

/**
 * Centres the card under the anchor (above it when it would overflow the bottom), caps its
 * width to the viewport minus the margins and clamps it inside the viewport.
 */
export function placeHoverCard(
  anchor: AnchorRect,
  preferredWidth: number,
  height: number,
  viewport: Viewport,
): HoverCardPlacement {
  const width = Math.max(
    0,
    Math.min(preferredWidth, viewport.width - 2 * VIEWPORT_MARGIN),
  );
  const maxLeft = viewport.width - width - VIEWPORT_MARGIN;
  const centred = anchor.left + anchor.width / 2 - width / 2;
  const left = Math.max(VIEWPORT_MARGIN, Math.min(centred, maxLeft));

  let top = anchor.bottom + ANCHOR_GAP;
  if (top + height > viewport.height - VIEWPORT_MARGIN) {
    top = anchor.top - height - ANCHOR_GAP;
  }
  if (top < VIEWPORT_MARGIN) top = VIEWPORT_MARGIN;

  return { top, left, width };
}
