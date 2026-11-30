import { Loader2 } from 'lucide-react';
import * as React from 'react';
import { Button } from '~/components/ui/button';
import { cn } from '~/lib/utils';
import { brandErrorPrimary, buttonDisabled, buttonLift } from './styles';

export interface DestructiveButtonProps extends Omit<
  React.ComponentProps<typeof Button>,
  'variant'
> {
  /** Whether the button is in a loading state */
  loading?: boolean;
  /** Whether to apply the soft-shadow lift (default: true) */
  depth?: boolean;
}

/**
 * A destructive action button with red styling and a soft-shadow lift.
 * Used for delete, remove, or other destructive actions.
 *
 * @example
 * ```tsx
 * <DestructiveButton onClick={handleDelete} loading={isDeleting}>
 *   Delete Item
 * </DestructiveButton>
 * ```
 */
const DestructiveButton = React.forwardRef<
  HTMLButtonElement,
  DestructiveButtonProps
>(
  (
    {
      loading = false,
      disabled,
      children,
      className,
      depth = true,
      size,
      touch = true,
      ...props
    },
    ref,
  ) => {
    const inner = loading ? (
      <>
        <Loader2 className="h-4 w-4 mr-2 animate-spin" />
        Deleting...
      </>
    ) : (
      children
    );

    return (
      <Button
        ref={ref}
        disabled={disabled || loading}
        size={size}
        touch={touch}
        className={cn(
          depth
            ? `${buttonLift} ${buttonDisabled} ${brandErrorPrimary} shadow-destructive/10`
            : brandErrorPrimary,
          className,
        )}
        {...props}
      >
        {inner}
      </Button>
    );
  },
);

DestructiveButton.displayName = 'DestructiveButton';

export { DestructiveButton };
