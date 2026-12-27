import * as React from 'react';
import { Button } from '~/components/ui/button';
import { cn } from '~/lib/utils';
import {
  brandGlowLift,
  brandGradient,
  brandGradientDisabled,
  brandLabelOnGradient,
  buttonDisabled,
  buttonLift,
  darkShadow,
} from './styles';

export type PrimaryButtonColor = 'green' | 'blue' | 'yellow';

export interface PrimaryButtonProps extends Omit<
  React.ComponentProps<typeof Button>,
  'variant'
> {
  /** Color theme for the button (omit for brand gradient) */
  color?: PrimaryButtonColor;
  /** Whether to apply the soft-shadow lift (default: true) */
  depth?: boolean;
}

const colorClasses: Record<PrimaryButtonColor, string> = {
  green:
    'bg-success-fill/60 hover:bg-success-fill/80 text-fill-foreground shadow-success/20',
  blue: 'bg-accent-fill hover:bg-accent-fill-hover hover:[filter:var(--primary-fill-hover-filter)] text-fill-foreground shadow-accent/30',
  yellow: 'bg-warning/80 hover:bg-warning/95 text-on-bright shadow-warning/20',
};

const primaryTextStroke = '[text-shadow:var(--label-shadow-tint)]';

const brandExtras = `${brandGlowLift} ${brandLabelOnGradient} ${brandGradientDisabled}`;

const PrimaryButton = React.forwardRef<HTMLButtonElement, PrimaryButtonProps>(
  (
    { color, className, children, depth = true, touch = true, ...props },
    ref,
  ) => {
    const isBrand = !color;
    return (
      <Button
        ref={ref}
        touch={touch}
        className={cn(
          depth && buttonLift,
          depth && buttonDisabled,
          !depth && darkShadow,
          isBrand
            ? [brandGradient, brandExtras]
            : [colorClasses[color], primaryTextStroke],
          className,
        )}
        {...props}
      >
        {children}
      </Button>
    );
  },
);

PrimaryButton.displayName = 'PrimaryButton';

export { PrimaryButton };
