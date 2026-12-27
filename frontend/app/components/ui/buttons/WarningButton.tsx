import { Loader2 } from 'lucide-react';
import * as React from 'react';
import { Button } from '~/components/ui/button';
import { cn } from '~/lib/utils';
import { brandButtonVariants } from './styles';

export interface WarningButtonProps extends Omit<
  React.ComponentProps<typeof Button>,
  'variant'
> {
  /** Whether the button is in a loading state */
  loading?: boolean;
}

/**
 * A warning button with orange theme styling and a soft-shadow lift.
 * Used for caution-level actions that aren't destructive.
 *
 * @example
 * ```tsx
 * <WarningButton onClick={handleWarningAction} loading={isProcessing}>
 *   Proceed with Caution
 * </WarningButton>
 * ```
 */
const WarningButton = React.forwardRef<HTMLButtonElement, WarningButtonProps>(
  (
    {
      loading = false,
      disabled,
      children,
      className,
      size,
      touch = true,
      ...props
    },
    ref,
  ) => {
    return (
      <Button
        ref={ref}
        disabled={disabled || loading}
        size={size}
        touch={touch}
        className={cn(brandButtonVariants.warning, className)}
        {...props}
      >
        {loading ? (
          <>
            <Loader2 className="h-4 w-4 mr-2 animate-spin" />
            Processing...
          </>
        ) : (
          children
        )}
      </Button>
    );
  },
);

WarningButton.displayName = 'WarningButton';

export { WarningButton };
