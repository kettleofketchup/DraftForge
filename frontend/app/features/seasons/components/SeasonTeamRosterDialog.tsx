import { InfoDialog } from '~/components/ui/dialogs';
import type { SeasonTeamOut } from '../schemas';
import { RosterList } from './RosterList';

interface Props {
  team: SeasonTeamOut | null;
  onOpenChange: (open: boolean) => void;
}

export function SeasonTeamRosterDialog({ team, onOpenChange }: Props) {
  return (
    <InfoDialog
      open={team !== null}
      onOpenChange={onOpenChange}
      title={team?.name ?? 'Roster'}
      description="Team roster"
      data-testid="season-team-roster-dialog"
    >
      {team && (
        <RosterList
          members={team.members}
          captainPk={team.captain?.pk}
          team={team}
        />
      )}
    </InfoDialog>
  );
}
