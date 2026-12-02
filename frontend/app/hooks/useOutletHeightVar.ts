import { useEffect, useState } from 'react';

/** Size sticky content below the navbar and optional banners. */
export function useOutletHeightVar(): (element: HTMLElement | null) => void {
  const [target, setTarget] = useState<HTMLElement | null>(null);
  useEffect(() => {
    const viewport = document.querySelector<HTMLElement>(
      '#outlet_root [data-slot="scroll-area-viewport"]',
    );
    if (!target || !viewport || typeof ResizeObserver === 'undefined') return;
    const update = () =>
      target.style.setProperty('--outlet-height', `${viewport.clientHeight}px`);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(viewport);
    return () => {
      observer.disconnect();
      target.style.removeProperty('--outlet-height');
    };
  }, [target]);
  return setTarget;
}
