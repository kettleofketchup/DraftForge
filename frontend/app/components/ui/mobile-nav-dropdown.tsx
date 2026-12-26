import {
  brandGlowLift,
  brandGradient,
  brandSecondary,
} from '~/components/ui/buttons';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '~/components/ui/select';
import { cn } from '~/lib/utils';

export interface MobileNavOption {
  value: string;
  label: string;
}

interface MobileNavDropdownProps {
  /** Subdued action label (e.g. "Navigate to", "Switch view") */
  label?: string;
  options: MobileNavOption[];
  value: string;
  onValueChange: (value: string) => void;
  className?: string;
  /** "primary" (bold gradient) for navbar, "secondary" (subtle) for in-page */
  variant?: 'primary' | 'secondary';
  /** data-testid on the wrapper (kept for backwards compatibility) */
  'data-testid'?: string;
  /** data-testid on the SelectTrigger so tests can open the dropdown */
  triggerTestId?: string;
  /** prefix for per-option SelectItem data-testids: `${prefix}${option.value}` */
  itemTestIdPrefix?: string;
}

/**
 * Branded mobile dropdown that replaces tab bars on narrow screens.
 * Primary variant: bold gradient lift for navbar.
 * Secondary variant: subtle translucent gradient for in-page tabs.
 */
export function MobileNavDropdown({
  label,
  options,
  value,
  onValueChange,
  className,
  variant = 'primary',
  'data-testid': testId,
  triggerTestId,
  itemTestIdPrefix,
}: MobileNavDropdownProps) {
  const isPrimary = variant === 'primary';

  return (
    <div
      data-testid={testId}
      className={cn(
        'rounded-lg',
        isPrimary
          ? [brandGradient, `shadow-lg ${brandGlowLift}`]
          : // Not a <Button>, so no hover base.
            [brandSecondary, '[--control-hover-base:transparent]'],
        className,
      )}
    >
      {/* Subdued action label */}
      {label && (
        <div
          className={cn(
            'text-[10px] font-medium uppercase tracking-wider px-3 pt-2',
            isPrimary
              ? 'text-primary-fill-foreground/50'
              : 'text-foreground-strong/50',
          )}
        >
          {label}
        </div>
      )}

      {/* Dropdown trigger with chevron indicator */}
      <Select value={value} onValueChange={onValueChange}>
        <SelectTrigger
          data-testid={triggerTestId}
          className={cn(
            'w-full h-10 border-0 rounded-none bg-transparent px-3 text-base font-semibold text-left justify-start focus-visible:ring-0 focus-visible:ring-offset-0 [&>svg:last-child]:text-current [&>svg:last-child]:h-5 [&>svg:last-child]:w-5',
            isPrimary
              ? 'dark:bg-primary-fill-inset dark:hover:bg-primary-fill-inset-hover text-primary-fill-foreground'
              : 'text-foreground-strong',
          )}
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent className="border-primary/30">
          {options.map((option) => (
            <SelectItem
              key={option.value}
              value={option.value}
              data-testid={
                itemTestIdPrefix
                  ? `${itemTestIdPrefix}${option.value}`
                  : undefined
              }
              className={cn(
                'min-h-[44px] flex items-center text-base cursor-pointer',
                option.value === value &&
                  'bg-secondary-ink/20 text-secondary-ink font-medium',
              )}
            >
              {option.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
