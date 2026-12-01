import { Search } from 'lucide-react';
import type * as React from 'react';
import { Input } from '~/components/ui/input';
import { cn } from '~/lib/utils';

export interface NavigationSearchFieldProps extends Omit<
  React.ComponentProps<'input'>,
  'value' | 'defaultValue' | 'onChange' | 'type' | 'children'
> {
  value: string;
  onValueChange(value: string): void;
  label: string;
  placeholder: string;
  status: string;
  statusId: string;
  shortcutHint?: React.ReactNode;
  'data-testid'?: string;
  'data-escape-clears'?: string;
}

export function NavigationSearchField({
  value,
  onValueChange,
  label,
  status,
  statusId,
  shortcutHint,
  className,
  ...props
}: NavigationSearchFieldProps): React.ReactElement {
  return (
    <div className="relative">
      <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
      <Input
        {...props}
        type="search"
        value={value}
        onChange={(event) => onValueChange(event.target.value)}
        aria-label={label}
        aria-describedby={statusId}
        className={cn('h-9 pr-8 pl-8', className)}
      />
      {shortcutHint}
      <p id={statusId} role="status" className="sr-only">
        {status}
      </p>
    </div>
  );
}
