import * as ScrollAreaPrimitive from '@radix-ui/react-scroll-area';
import * as React from 'react';

import { cn } from '~/lib/utils';

interface ScrollAreaProps extends React.ComponentProps<
  typeof ScrollAreaPrimitive.Root
> {
  /** Control scrollbar visibility: "auto" (default), "always", "scroll", "hover" */
  type?: 'auto' | 'always' | 'scroll' | 'hover';
  viewportProps?: React.ComponentProps<typeof ScrollAreaPrimitive.Viewport> & {
    'data-testid'?: string;
  };
}

// Padding utilities, with any variant prefix (`sm:px-4`, `-mx-6` is margin and stays).
const PADDING = /^(?:[\w-]+:)*!?p[xytrblse]?-/;

/**
 * Padding in `className` pads the scrolling content: it is applied to the viewport, not the
 * root. On the root it only shrinks the viewport, which then clips focus rings and outlines of
 * controls flush with its edge (the `-mx-6 px-6` dialog pattern did exactly that).
 */
function ScrollArea({
  className,
  children,
  type = 'auto',
  viewportProps,
  ...props
}: ScrollAreaProps) {
  const tokens = (className ?? '').split(/\s+/).filter(Boolean);
  const rootClass = tokens.filter((t) => !PADDING.test(t)).join(' ');
  const contentPadding = tokens.filter((t) => PADDING.test(t)).join(' ');
  return (
    <ScrollAreaPrimitive.Root
      data-slot="scroll-area"
      className={cn('relative flex flex-col', rootClass)}
      type={type}
      {...props}
    >
      <ScrollAreaPrimitive.Viewport
        data-slot="scroll-area-viewport"
        {...viewportProps}
        className={cn(
          'focus-visible:ring-ring/50 size-full min-h-0 flex-1 rounded-[inherit] transition-[color,box-shadow] outline-none focus-visible:ring-[3px] focus-visible:outline-1',
          contentPadding,
          viewportProps?.className,
        )}
      >
        {children}
      </ScrollAreaPrimitive.Viewport>
      <ScrollBar />
      <ScrollAreaPrimitive.Corner />
    </ScrollAreaPrimitive.Root>
  );
}

function ScrollBar({
  className,
  orientation = 'vertical',
  ...props
}: React.ComponentProps<typeof ScrollAreaPrimitive.ScrollAreaScrollbar>) {
  return (
    <ScrollAreaPrimitive.ScrollAreaScrollbar
      data-slot="scroll-area-scrollbar"
      orientation={orientation}
      className={cn(
        'flex touch-none p-px transition-colors select-none',
        orientation === 'vertical' &&
          'h-full w-2.5 border-l border-l-transparent',
        orientation === 'horizontal' &&
          'h-2.5 flex-col border-t border-t-transparent',
        className,
      )}
      {...props}
    >
      <ScrollAreaPrimitive.ScrollAreaThumb
        data-slot="scroll-area-thumb"
        className="bg-border relative flex-1 rounded-full"
      />
    </ScrollAreaPrimitive.ScrollAreaScrollbar>
  );
}

export { ScrollArea, ScrollBar };
