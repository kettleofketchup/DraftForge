import { Loader2 } from 'lucide-react';
import * as React from 'react';
import { Button } from '~/components/ui/button';
import { cn } from '~/lib/utils';
import { brandButtonVariants } from './styles';

export interface SubmitButtonProps extends Omit<
  React.ComponentProps<typeof Button>,
  'type'
> {
  /** Whether the button is in a loading state */
  loading?: boolean;
  /** Text to display when loading (defaults to "Submitting...") */
  loadingText?: string;
  /** Whether to apply the soft-shadow lift (default: true) */
  depth?: boolean;
}

/**
 * A submit button with brand gradient styling and a soft-shadow lift for form submissions.
 * Automatically sets type="submit" and handles loading states.
 *
 * @example
 * ```tsx
 * <SubmitButton loading={isSubmitting} loadingText="Saving...">
 *   Save Changes
 * </SubmitButton>
 * ```
 */
const SubmitButton = React.forwardRef<HTMLButtonElement, SubmitButtonProps>(
  (
    {
      loading = false,
      loadingText = 'Submitting...',
      disabled,
      children,
      className,
      depth = true,
      touch = true,
      ...props
    },
    ref,
  ) => {
    return (
      <Button
        ref={ref}
        touch={touch}
        type="submit"
        disabled={disabled || loading}
        className={cn(
          depth
            ? brandButtonVariants.success
            : 'bg-success-fill/80 text-fill-foreground hover:bg-success-fill/95',
          className,
        )}
        {...props}
      >
        {loading ? (
          <>
            <Loader2 className="h-4 w-4 mr-2 animate-spin" />
            {loadingText}
          </>
        ) : (
          children
        )}
      </Button>
    );
  },
);

SubmitButton.displayName = 'SubmitButton';

export { SubmitButton };
