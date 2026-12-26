import * as React from 'react';
import { Button } from '~/components/ui/button';
import { cn } from '~/lib/utils';
import {
  brandButtonVariants,
  brandNeutralOpaque,
  brandNeutralOpaqueLift,
} from './styles';

export type CancelButtonVariant = 'default' | 'success' | 'destructive';

export interface CancelButtonProps extends Omit<
  React.ComponentProps<typeof Button>,
  'variant'
> {
  /** Whether to apply the soft-shadow lift (default: true) */
  depth?: boolean;
  /** Color variant - 'success' for green cancel (e.g., in warning dialogs) */
  variant?: CancelButtonVariant;
}

/**
 * A cancel button with outline styling and an optional soft-shadow lift.
 * Can be wrapped with DialogClose for dialog dismissal.
 *
 * @example
 * ```tsx
 * <CancelButton onClick={handleCancel}>Cancel</CancelButton>
 *
 * // Green cancel button for warning dialogs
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
      depth = true,
      variant = 'default',
      touch = true,
      ...props
    },
    ref,
  ) => {
    const variantStyles = {
      default: depth ? brandNeutralOpaqueLift : brandNeutralOpaque,
      success: depth
        ? brandButtonVariants.success
        : 'bg-success-fill/80 text-fill-foreground hover:bg-success-fill/95',
      destructive: depth
        ? brandButtonVariants.destructive
        : 'bg-destructive-fill text-fill-foreground hover:bg-destructive-fill/90',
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
