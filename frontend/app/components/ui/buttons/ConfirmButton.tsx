import { Loader2 } from 'lucide-react';
import * as React from 'react';
import { Button } from '~/components/ui/button';
import { cn } from '~/lib/utils';
import { brandButtonVariants, brandGradient } from './styles';

export type ConfirmButtonVariant =
  | 'default'
  | 'destructive'
  | 'warning'
  | 'success';

export interface ConfirmButtonProps extends Omit<
  React.ComponentProps<typeof Button>,
  'variant'
> {
  /** Whether the button is in a loading state */
  loading?: boolean;
  /** Visual variant */
  variant?: ConfirmButtonVariant;
  /** Whether to apply the soft-shadow lift (default: true) */
  depth?: boolean;
  /** Overrides the variant's default loading label (e.g. "Applying..."). */
  loadingText?: string;
}

/**
 * A confirm action button with a soft-shadow lift for use in dialogs.
 * Supports multiple variants for different action types.
 *
 * @example
 * ```tsx
 * // Default confirm
 * <ConfirmButton onClick={handleConfirm}>Confirm</ConfirmButton>
 *
 * // Destructive (delete actions)
 * <ConfirmButton variant="destructive" loading={isDeleting}>
 *   Delete
 * </ConfirmButton>
 *
 * // Warning (restart, undo actions)
 * <ConfirmButton variant="warning" onClick={handleRestart}>
 *   Restart Draft
 * </ConfirmButton>
 *
 * // Success (approve, accept actions)
 * <ConfirmButton variant="success" onClick={handleApprove}>
 *   Approve
 * </ConfirmButton>
 * ```
 */
const ConfirmButton = React.forwardRef<HTMLButtonElement, ConfirmButtonProps>(
  (
    {
      loading = false,
      disabled,
      children,
      className,
      variant = 'default',
      depth = true,
      loadingText,
      touch = true,
      ...props
    },
    ref,
  ) => {
    const variantStyles = {
      default: depth ? brandButtonVariants.success : brandGradient,
      destructive: depth
        ? brandButtonVariants.destructive
        : 'bg-destructive-fill text-fill-foreground hover:bg-destructive-fill/90',
      warning: depth
        ? brandButtonVariants.warning
        : 'bg-warning text-warning-foreground hover:bg-warning/90',
      success: depth ? brandButtonVariants.success : brandGradient,
    };

    const defaultLoadingText = {
      default: 'Confirming...',
      destructive: 'Deleting...',
      warning: 'Processing...',
      success: 'Saving...',
    };

    const inner = loading ? (
      <>
        <Loader2 className="h-4 w-4 mr-2 animate-spin" />
        {loadingText ?? defaultLoadingText[variant]}
      </>
    ) : (
      children
    );

    return (
      <Button
        ref={ref}
        touch={touch}
        disabled={disabled || loading}
        className={cn(variantStyles[variant], className)}
        {...props}
      >
        {inner}
      </Button>
    );
  },
);

ConfirmButton.displayName = 'ConfirmButton';

export { ConfirmButton };
