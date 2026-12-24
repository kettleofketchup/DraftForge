import { ArrowRight } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { Badge } from '~/components/ui/badge';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import { Card } from '~/components/ui/card';
import {
  SEASON_STATUS_LABELS,
  SEASON_STATUS_VARIANT,
  seasonRowSummary,
  seasonTitle,
} from '../format';
import type { SeasonListItem } from '../schemas';
import { RegisterTeamDialog } from './RegisterTeamDialog';

interface Props {
  leagueId: number;
  season: SeasonListItem;
}

export function seasonHref(leagueId: number, seasonId: number): string {
  return `/leagues/${leagueId}/seasons/${seasonId}`;
}

export function SeasonListRow({ leagueId, season }: Props) {
  const navigate = useNavigate();
  const [registering, setRegistering] = useState(false);
  return (
    <Card
      className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
      data-testid={`season-row-${season.pk}`}
    >
      <div className="flex min-w-0 flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold wrap-anywhere">
            {seasonTitle(season)}
          </span>
          <Badge
            variant={SEASON_STATUS_VARIANT[season.status]}
            data-testid={`season-row-status-${season.pk}`}
          >
            {SEASON_STATUS_LABELS[season.status]}
          </Badge>
        </div>
        <span className="text-sm text-muted-foreground">
          {seasonRowSummary(season)}
        </span>
      </div>
      <div className="flex flex-col gap-2 sm:flex-row">
        {season.viewer_can_register && (
          <PrimaryButton
            size="sm"
            type="button"
            className="w-full sm:w-auto"
            onClick={() => setRegistering(true)}
            data-testid={`season-row-register-${season.pk}`}
          >
            Register team
          </PrimaryButton>
        )}
        <SecondaryButton asChild size="sm" className="w-full sm:w-auto">
          <Link
            to={seasonHref(leagueId, season.pk)}
            data-testid={`season-row-view-${season.pk}`}
          >
            View season
            <ArrowRight className="ml-1 h-4 w-4" />
          </Link>
        </SecondaryButton>
      </div>
      {registering && (
        <RegisterTeamDialog
          seasonId={season.pk}
          leagueId={leagueId}
          onOpenChange={setRegistering}
          onRegistered={() => navigate(seasonHref(leagueId, season.pk))}
        />
      )}
    </Card>
  );
}
