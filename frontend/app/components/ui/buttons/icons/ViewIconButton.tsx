import { Eye } from 'lucide-react';
import * as React from 'react';
import { Button } from '~/components/ui/button';
import { FastTooltip } from '~/components/ui/tooltip';
import { cn } from '~/lib/utils';
import { brandGlowLift, brandGradient, buttonLift } from '../styles';

export interface ViewIconButtonProps extends Omit<
  React.ComponentProps<typeof Button>,
  'variant' | 'size'
> {
  /** Optional tooltip text */
  tooltip?: string;
}

/**
 * A view icon button with brand gradient styling and circular shape.
 * Optionally displays a tooltip on hover.
 *
 * @example
 * ```tsx
 * <ViewIconButton onClick={handleView} tooltip="View details" />
 * ```
 */
const ViewIconButton = React.forwardRef<HTMLButtonElement, ViewIconButtonProps>(
  ({ tooltip, className, ...props }, ref) => {
    const button = (
      <Button
        ref={ref}
        size="icon"
        touch={false}
        className={cn(
          'rounded-full',
          brandGradient,
          buttonLift,
          brandGlowLift,
          '[&_svg]:text-white [&_svg]:drop-shadow-[1px_1px_1px_rgba(0,0,0,0.5)]',
          className,
        )}
        {...props}
      >
        <Eye className="h-4 w-4" />
        <span className="sr-only">{tooltip || 'View'}</span>
      </Button>
    );

    if (tooltip) {
      return <FastTooltip content={tooltip}>{button}</FastTooltip>;
    }

    return button;
  },
);

ViewIconButton.displayName = 'ViewIconButton';

export { ViewIconButton };
