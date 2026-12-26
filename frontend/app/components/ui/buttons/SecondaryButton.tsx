import * as React from 'react';
import { Button } from '~/components/ui/button';
import { cn } from '~/lib/utils';
import {
  brandSecondary,
  brandSecondaryLift,
  buttonDisabled,
  buttonLift,
} from './styles';

export type SecondaryColor =
  | 'green'
  | 'blue'
  | 'purple'
  | 'orange'
  | 'red'
  | 'sky'
  | 'cyan'
  | 'emerald';

export interface SecondaryButtonProps extends Omit<
  React.ComponentProps<typeof Button>,
  'variant'
> {
  /** Optional background color for contextual actions */
  color?: SecondaryColor;
  /** Whether to apply the soft-shadow lift (default: false for brand, true for colored) */
  depth?: boolean;
}

const colorStyles: Record<SecondaryColor, string> = {
  green: `${buttonLift} ${buttonDisabled} bg-success-fill/45 hover:bg-success-fill/60 text-fill-foreground shadow-success/20`,
  blue: `${buttonLift} ${buttonDisabled} bg-accent-fill/75 hover:bg-accent-fill/95 text-fill-foreground shadow-accent/30`,
  purple: `${buttonLift} ${buttonDisabled} bg-selection-fill/65 hover:bg-selection-fill/80 text-fill-foreground shadow-selection/25`,
  orange: `${buttonLift} ${buttonDisabled} bg-warning-fill/45 hover:bg-warning-fill/60 text-fill-foreground shadow-warning/20`,
  red: `${buttonLift} ${buttonDisabled} bg-destructive-fill/60 hover:bg-destructive-fill/75 text-fill-foreground shadow-destructive/25`,
  sky: `${buttonLift} ${buttonDisabled} bg-accent-fill/75 hover:bg-accent-fill/95 text-fill-foreground shadow-accent/30`,
  cyan: `${buttonLift} ${buttonDisabled} bg-interactive-fill/55 hover:bg-interactive-fill/70 text-fill-foreground shadow-interactive/15`,
  emerald: `${buttonLift} ${buttonDisabled} bg-success-fill/40 hover:bg-success-fill/55 text-fill-foreground shadow-success/15`,
};

/**
 * A secondary action button with brand violet styling by default.
 * Default is translucent violet tint (same as the Stats button in team drafts).
 * Pass `color` for contextual colored variants.
 *
 * @example
 * ```tsx
 * // Brand secondary (default) - translucent violet tint
 * <SecondaryButton onClick={handleAction}>Stats</SecondaryButton>
 *
 * // With soft-shadow lift
 * <SecondaryButton depth>Secondary with Depth</SecondaryButton>
 *
 * // Colored variant for contextual actions
 * <SecondaryButton color="sky" size="sm">Regenerate</SecondaryButton>
 * ```
 */
const SecondaryButton = React.forwardRef<
  HTMLButtonElement,
  SecondaryButtonProps
>(({ color, className, children, depth, touch = true, ...props }, ref) => {
  const useDepth = depth ?? !!color;
  const styles = color
    ? colorStyles[color]
    : useDepth
      ? brandSecondaryLift
      : brandSecondary;

  return (
    <Button
      ref={ref}
      touch={touch}
      // No variant prop — brand styles fully control appearance via className.
      // Passing variant="secondary" introduces shadcn classes that override brand bg.
      className={cn(
        styles,
        !useDepth && 'shadow-lg shadow-black/30',
        className,
      )}
      {...props}
    >
      {children}
    </Button>
  );
});

SecondaryButton.displayName = 'SecondaryButton';

export { SecondaryButton };
