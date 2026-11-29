import * as React from 'react';
import { Kbd } from '~/components/ui/kbd';
import { LazyTooltip } from '~/components/ui/tooltip';
import { cn } from '~/lib/utils';

export interface HotkeyBadgeProps {
  /** The key label to display (e.g. "1", "↵", "⌫"). */
  hotkey: string;
  /**
   * Optional override for the tooltip text. Defaults to
   * `Press <hotkey> for keyboard shortcut`. Pass `null` to disable.
   */
  tooltip?: React.ReactNode | null;
  className?: string;
}

/**
 * A small keycap badge anchored to the top-left of a relatively-positioned
 * parent. Brand buttons wire this through a `hotkey` prop so that callers can
 * surface page-level keyboard shortcuts without hand-rolling positioning each
 * time. The underlying element is the brand `<Kbd>` so the styling rules in
 * the brand review (see /brand → keyboard hints) still apply.
 *
 * Hovering the badge surfaces a `LazyTooltip` describing the shortcut. The
 * lazy variant is used because this badge can appear on many buttons across
 * dense lists; eager Tooltips would inflate render counts.
 */
export function HotkeyBadge({ hotkey, tooltip, className }: HotkeyBadgeProps) {
  // Bold text, not Kbd: inside a tooltip the shadcn Kbd's `text-background`
  // override renders the keycap nearly invisible against the tooltip's bg.
  const tooltipContent =
    tooltip === null
      ? null
      : (tooltip ?? (
          <>
            Press <strong className="font-semibold">{hotkey}</strong> for
            keyboard shortcut
          </>
        ));

  // The span owns positioning and pointer events: Kbd sets `pointer-events-none`,
  // which would block tooltip hover, and LazyTooltip's asChild TooltipTrigger
  // attaches its ref and handlers here. aria-hidden keeps the key out of the
  // parent button's accessible name; the tooltip supplies it via aria-describedby.
  const badge = (
    // data-overhang: the keycap hangs off the button corner by design.
    <span
      className={cn('absolute -top-1.5 -left-1.5 z-10 inline-flex cursor-help')}
      aria-hidden="true"
      data-overhang
    >
      <Kbd
        className={cn(
          'h-4 min-w-4 rounded px-1 text-[10px] font-semibold shadow-sm border border-border bg-base-300 text-foreground',
          className,
        )}
      >
        {hotkey}
      </Kbd>
    </span>
  );

  if (tooltipContent === null) return badge;
  return <LazyTooltip content={tooltipContent}>{badge}</LazyTooltip>;
}
