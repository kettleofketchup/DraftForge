import type { ReactNode } from 'react';
import { Badge } from '~/components/ui/badge';
import { Card } from '~/components/ui/card';
import { TEAM_STATUS_LABELS, TEAM_STATUS_VARIANT } from '../format';
import type { SeasonTeamOut } from '../schemas';
import { RosterList } from './RosterList';

interface Props {
  team: SeasonTeamOut;
  isCaptain: boolean;
  rosterLocked: boolean;
  actions?: ReactNode;
  /** Replaces the read-only roster (and its lock badge), e.g. the captain's editor. */
  roster?: ReactNode;
}

export function ViewerTeamCard({
  team,
  isCaptain,
  rosterLocked,
  actions,
  roster,
}: Props) {
  return (
    <Card className="flex flex-col gap-3 p-4" data-testid="season-viewer-team">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm text-muted-foreground">Your team</span>
        <span className="font-semibold wrap-anywhere">{team.name}</span>
        <Badge variant={TEAM_STATUS_VARIANT[team.status]}>
          {TEAM_STATUS_LABELS[team.status]}
        </Badge>
        {isCaptain && <Badge variant="secondary">You are captain</Badge>}
        {rosterLocked && !roster && (
          <Badge variant="outline">Roster locked</Badge>
        )}
      </div>
      {team.status_reason && (
        <p className="text-sm text-muted-foreground">{team.status_reason}</p>
      )}
      {roster ?? (
        <RosterList
          members={team.members}
          captainPk={team.captain?.pk}
          testIdPrefix="season-viewer-roster"
          team={team}
        />
      )}
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </Card>
  );
}
