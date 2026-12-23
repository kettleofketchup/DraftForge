import type { ReactNode } from 'react';
import { Badge } from '~/components/ui/badge';
import {
  EntityBreadcrumb,
  type BreadcrumbSegment,
} from '~/components/ui/entity-breadcrumb';
import { EntityIcon } from '~/components/ui/entity-icons';
import {
  formatDescription,
  SEASON_STATUS_LABELS,
  SEASON_STATUS_VARIANT,
  seasonTitle,
  weeklySlotLabel,
} from '../format';
import type { SeasonDetail } from '../schemas';

export interface SeasonHeaderLeague {
  pk?: number;
  name: string;
  organization?: { pk: number; name: string } | null;
}

interface Props {
  season: SeasonDetail;
  league: SeasonHeaderLeague | null;
  actions?: ReactNode;
}

export function seasonBreadcrumb(
  season: Pick<SeasonDetail, 'name' | 'number'>,
  league: SeasonHeaderLeague | null,
): BreadcrumbSegment[] {
  const segments: BreadcrumbSegment[] = [];
  if (league?.organization) {
    segments.push({
      type: 'organization',
      label: league.organization.name,
      href: `/organizations/${league.organization.pk}`,
    });
  }
  if (league) {
    segments.push({
      type: 'league',
      label: league.name,
      href: league.pk ? `/leagues/${league.pk}/seasons` : undefined,
    });
  }
  segments.push({ type: 'season', label: seasonTitle(season) });
  return segments;
}

export function SeasonHeader({ season, league, actions }: Props) {
  return (
    <div className="flex flex-col gap-3" data-testid="season-header">
      <EntityBreadcrumb segments={seasonBreadcrumb(season, league)} />
      <div className="flex flex-col items-start gap-3 sm:flex-row sm:justify-between">
        <div className="flex min-w-0 flex-col gap-2">
          <div className="flex items-center gap-3">
            <EntityIcon type="season" size="md" className="text-primary" />
            <h1 className="text-xl! md:text-3xl! font-bold wrap-anywhere">
              {seasonTitle(season)}
            </h1>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            <Badge
              variant={SEASON_STATUS_VARIANT[season.status]}
              data-testid="season-status"
            >
              {SEASON_STATUS_LABELS[season.status]}
            </Badge>
            <span>{formatDescription(season)}</span>
            <span aria-hidden>·</span>
            <span>Matches {weeklySlotLabel(season)}</span>
          </div>
        </div>
        {actions}
      </div>
    </div>
  );
}
