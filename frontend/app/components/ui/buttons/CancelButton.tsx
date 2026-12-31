import * as React from 'react';
import { Button } from '~/components/ui/button';
import { cn } from '~/lib/utils';
import { brandButtonVariants, brandNeutralOpaqueLift } from './styles';

export type CancelButtonVariant = 'default' | 'success' | 'destructive';

export interface CancelButtonProps extends Omit<
  React.ComponentProps<typeof Button>,
  'variant'
> {
  /** Color variant - 'success' uses the main action gradient (e.g., in warning dialogs) */
  variant?: CancelButtonVariant;
}

/**
 * A cancel button with outline styling and a soft-shadow lift.
 * Can be wrapped with DialogClose for dialog dismissal.
 *
 * @example
 * ```tsx
 * <CancelButton onClick={handleCancel}>Cancel</CancelButton>
 *
 * // Main action gradient, for warning dialogs
 * <CancelButton variant="success">Cancel</CancelButton>
 *
 * // Red cancel button for destructive emphasis
 * <CancelButton variant="destructive">Cancel</CancelButton>
 *
 * // With DialogClose
 * <DialogClose asChild>
 *   <CancelButton>Cancel</CancelButton>
 * </DialogClose>
 * ```
 */
const CancelButton = React.forwardRef<HTMLButtonElement, CancelButtonProps>(
  (
    {
      children = 'Cancel',
      className,
      variant = 'default',
      touch = true,
      ...props
    },
    ref,
  ) => {
    const variantStyles = {
      default: brandNeutralOpaqueLift,
      success: brandButtonVariants.success,
      destructive: brandButtonVariants.destructive,
    };

    return (
      <Button
        ref={ref}
        touch={touch}
        // No variant prop — brand styles fully control appearance via className.
        // Passing variant="outline" introduces dark: prefixed classes that override brand bg.
        className={cn(variantStyles[variant], className)}
        {...props}
      >
        {children}
      </Button>
    );
  },
);

CancelButton.displayName = 'CancelButton';

export { CancelButton };
