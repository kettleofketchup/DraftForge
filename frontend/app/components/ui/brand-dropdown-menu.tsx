import { ChevronDown } from 'lucide-react';
import { Fragment } from 'react';
import { Button } from '~/components/ui/button';
import {
  brandBg,
  brandErrorBg,
  brandGlowLift,
  brandGradient,
  brandLabelOnGradient,
  brandSecondary,
  buttonDisabled,
  buttonLift,
} from '~/components/ui/buttons';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '~/components/ui/dropdown-menu';
import type { DialogOpenerProps } from '~/hooks/useDialogOpener';
import { cn } from '~/lib/utils';

export interface BrandDropdownAction {
  key: string;
  icon: React.ReactNode;
  label: string;
  onClick: () => void;
  variant?: 'default' | 'primary' | 'edit' | 'success' | 'destructive';
  disabled?: boolean;
  'data-testid'?: string;
  /** From `useDialogOpener`, when the item opens a dialog. */
  opener?: DialogOpenerProps;
}

interface BrandDropdownMenuProps {
  /** Button label text */
  label: string;
  /** Optional icon before label */
  icon?: React.ReactNode;
  /** Menu items */
  actions: BrandDropdownAction[];
  /** Optional group label inside the menu */
  menuLabel?: string;
  /** Visual style */
  variant?: 'primary' | 'secondary' | 'admin';
  className?: string;
  'data-testid'?: string;
}

// hover: + focus: both set — shadcn item base carries focus:bg-accent that races merge order.
const variantStyles = {
  default: 'text-foreground hover:bg-selection/20 focus:bg-selection/20',
  primary:
    'text-primary font-medium [&_svg]:text-primary hover:bg-selection/20 focus:bg-selection/20',
  edit: 'text-success focus:text-success font-medium [&_svg]:text-success hover:bg-success/20 focus:bg-success/20',
  success:
    'text-success focus:text-success font-medium [&_svg]:text-success hover:bg-success/20 focus:bg-success/20',
  destructive:
    'text-error focus:text-error font-medium [&_svg]:text-error hover:bg-error/20 focus:bg-error/20',
} as const;

// Reuse shared button lift recipes so trigger matches its sibling standalone button at rest.
const triggerVariants = {
  primary: `${buttonLift} ${buttonDisabled} ${brandGradient} ${brandGlowLift} ${brandLabelOnGradient} disabled:[&_svg]:text-disabled-icon border-0`,
  secondary: `${buttonLift} ${buttonDisabled} ${brandSecondary}`,
  admin: `${buttonLift} ${buttonDisabled} ${brandErrorBg} hover:bg-brand-error-hover text-foreground hover:[filter:var(--primary-fill-hover-filter)] shadow-error/10`,
} as const;

/**
 * Branded dropdown menu with a labeled trigger button.
 * Variants:
 * - primary: brand gradient trigger (for main CTAs)
 * - secondary: outline trigger (general actions)
 * - admin: brandErrorBg trigger (admin/destructive action groups)
 */
export function BrandDropdownMenu({
  label,
  icon,
  actions,
  menuLabel,
  variant = 'secondary',
  className,
  'data-testid': testId,
}: BrandDropdownMenuProps) {
  const visibleActions = actions.filter((a) => !a.disabled);
  if (visibleActions.length === 0) return null;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          size="sm"
          data-testid={testId}
          className={cn('gap-1.5', triggerVariants[variant], className)}
        >
          {icon}
          {label}
          <ChevronDown className="h-3.5 w-3.5 opacity-70" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="start"
        data-testid={testId ? `${testId}-menu` : undefined}
        className={cn(
          brandBg,
          'border-primary/30 min-w-[200px] p-1.5 space-y-0.5',
        )}
      >
        {menuLabel && (
          <>
            <DropdownMenuLabel className="text-xs text-muted-foreground px-3 py-1.5">
              {menuLabel}
            </DropdownMenuLabel>
            <DropdownMenuSeparator className="bg-border/50" />
          </>
        )}
        {actions.map((action, idx) => (
          <Fragment key={action.key}>
            {idx > 0 && (
              <DropdownMenuSeparator className="!my-0 bg-border/40" />
            )}
            <DropdownMenuItem
              {...action.opener}
              onClick={action.onClick}
              disabled={action.disabled}
              data-testid={action['data-testid']}
              className={cn(
                'min-h-[36px] flex items-center gap-2.5 px-3 py-2 text-sm cursor-pointer rounded-md',
                variantStyles[action.variant ?? 'default'],
              )}
            >
              {action.icon}
              {action.label}
            </DropdownMenuItem>
          </Fragment>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
