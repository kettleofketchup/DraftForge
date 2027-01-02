import type { JSX, ReactNode } from 'react';
import { Badge } from '~/components/ui/badge';
import { cn } from '~/lib/utils';
import { seasonPill, type SeasonPill } from '../statusTone';

export function SeasonStatusBadge(
  props: SeasonPill & {
    className?: string;
    'data-testid'?: string;
    children?: ReactNode;
  },
): JSX.Element {
  const { className, children, 'data-testid': dataTestId } = props;
  const pill = seasonPill({
    kind: props.kind,
    status: props.status,
  } as SeasonPill);
  return (
    <Badge
      variant="outline"
      className={cn(pill.className, className)}
      data-testid={dataTestId}
    >
      {children}
      {pill.label}
    </Badge>
  );
}
