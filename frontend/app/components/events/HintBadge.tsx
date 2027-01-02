import type { ReactNode } from 'react';

import { Badge } from '~/components/ui/badge';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '~/components/ui/tooltip';

/** A focusable row badge that explains itself in a tooltip. */
export function HintBadge({
  hint,
  variant = 'outline',
  testId,
  children,
}: {
  hint: string;
  variant?: 'outline' | 'secondary';
  testId: string;
  children: ReactNode;
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge variant={variant} tabIndex={0} data-testid={testId}>
          {children}
        </Badge>
      </TooltipTrigger>
      <TooltipContent className="max-w-64">{hint}</TooltipContent>
    </Tooltip>
  );
}
