import { Trash2 } from 'lucide-react';
import * as React from 'react';
import { Button } from '~/components/ui/button';
import { FastTooltip } from '~/components/ui/tooltip';
import { cn } from '~/lib/utils';

export type IconButtonSize = 'sm' | 'default';

export interface TrashIconButtonProps extends Omit<
  React.ComponentProps<typeof Button>,
  'variant' | 'size'
> {
  /** Optional tooltip text */
  tooltip?: string;
  /** Button size */
  size?: IconButtonSize;
}

const iconClasses: Record<IconButtonSize, string> = {
  sm: 'h-3 w-3',
  default: 'h-4 w-4',
};

/**
 * A trash/delete icon button with destructive styling.
 * Optionally displays a tooltip on hover.
 *
 * @example
 * ```tsx
 * <TrashIconButton onClick={handleDelete} tooltip="Delete item" />
 * <TrashIconButton size="sm" onClick={handleRemove} />
 * ```
 */
const TrashIconButton = React.forwardRef<
  HTMLButtonElement,
  TrashIconButtonProps
>(
  (
    { tooltip, size = 'default', className, type = 'button', ...props },
    ref,
  ) => {
    const button = (
      <Button
        ref={ref}
        type={type}
        variant="destructive"
        size={size === 'sm' ? 'icon-sm' : 'icon'}
        className={cn(
          'rounded-full',
          'shadow-lg shadow-destructive/25 transition-all duration-75',
          className,
        )}
        {...props}
      >
        <Trash2 className={iconClasses[size]} />
        <span className="sr-only">{tooltip || 'Delete'}</span>
      </Button>
    );

    if (tooltip) {
      return <FastTooltip content={tooltip}>{button}</FastTooltip>;
    }

    return button;
  },
);

TrashIconButton.displayName = 'TrashIconButton';

export { TrashIconButton };
