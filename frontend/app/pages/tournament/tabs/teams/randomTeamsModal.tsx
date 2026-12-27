import { UsersRound } from 'lucide-react';
import React, { useState } from 'react';
import { TeamCard } from '~/components/team/teamCard';
import type { TeamType } from '~/components/tournament/types';
import {
  CancelButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '~/components/ui/tooltip';

import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '~/components/ui/dialog';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { createTeams } from './createTeams';

import { ScrollArea } from '@radix-ui/react-scroll-area';
import { TEAMS_BUTTONS_WIDTH } from '~/components/constants';
import { DIALOG_CSS, SCROLLAREA_CSS } from '~/components/reusable/modal';
import { useCanEditTournamentFromServer } from '~/features/tournament-viewer/queries';
import { CreateTeamsButton } from './createTeamsButton';
interface Props {
  users: UserType[];
  teamSize?: number;
}

interface TeamsViewProps {
  teams: TeamType[];
}

const TeamsView: React.FC<TeamsViewProps> = ({ teams }) => (
  <div
    className="flex grid grid-flow-row-dense
        align-middle content-center justify-center
         grid-cols-1 lg:grid-cols-2 2xl:grid-cols-2
         mb-0 mt-0 p-0 bg-base-500 w-full"
  >
    {teams.map((team, idx) => (
      <TeamCard
        team={team}
        key={`team-${idx}-${team.name}`}
        edit={false}
        compact={true}
      />
    ))}
  </div>
);

export const RandomizeTeamsModal: React.FC<Props> = ({
  users,
  teamSize = 5,
}) => {
  const tournament = useUserStore((state) => state.tournament);
  const canEdit = useCanEditTournamentFromServer(tournament?.pk);
  const TriggerButton = canEdit ? PrimaryButton : SecondaryButton;

  // Don't run createTeams until modal is opened - it's expensive (O(n²) with 100 iterations)
  const [teams, setTeams] = useState<TeamType[]>([]);
  const [open, setOpen] = useState(false);

  const handleOpenChange = (isOpen: boolean) => {
    setOpen(isOpen);
    // Generate teams when opening the modal (fresh generation each time)
    if (isOpen && users.length > 0) {
      setTeams(createTeams(users, teamSize));
    }
  };

  const handleRegenerate = () => {
    setTeams(createTeams(users, teamSize));
  };
  const dialogButton = () => {
    return (
      <TooltipProvider>
        <Tooltip>
          <TooltipTrigger asChild>
            <DialogTrigger asChild>
              <TriggerButton
                className={`flex-1 sm:flex-none sm:w-[${TEAMS_BUTTONS_WIDTH}]`}
                data-testid="createTeamsBtn"
                aria-label="Open create teams modal"
              >
                <UsersRound className="mr-1.5 sm:mr-2" />
                <span className="sm:hidden">Teams</span>
                <span className="hidden sm:inline">Create Teams</span>
              </TriggerButton>
            </DialogTrigger>
          </TooltipTrigger>
          <TooltipContent>
            <p>Randomize Teams using Player MMR</p>
          </TooltipContent>
        </Tooltip>
      </TooltipProvider>
    );
  };
  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      {dialogButton()}
      <DialogContent className={`${DIALOG_CSS}`}>
        {/* pl-2 keeps the Regenerate button's ring and hover growth inside the scroll clip. */}
        <ScrollArea className={`${SCROLLAREA_CSS} pl-2`}>
          <DialogHeader>
            <DialogTitle>Auto-created Teams</DialogTitle>
            <DialogDescription>
              Teams are generated based on user MMR. You can regenerate to
              reshuffle.
            </DialogDescription>
          </DialogHeader>
          <div className="flex flex-row items-center gap-4 mb-4">
            <SecondaryButton
              color="sky"
              onClick={handleRegenerate}
              data-testid="regenerateTeamsBtn"
              aria-label="Regenerate teams with new randomization"
            >
              Regenerate Teams
            </SecondaryButton>
          </div>
          {/* The 1px paddings keep the cards' outer ring inside the scroll clip. */}
          <div className="overflow-y-auto max-h-[calc(70vh+2px)] -my-px -ml-px py-px pl-px pr-2">
            <TeamsView teams={teams} key={`teams-${tournament.pk}`} />
          </div>
        </ScrollArea>
        <DialogFooter>
          <CreateTeamsButton
            tournament={tournament}
            teams={teams}
            dialogOpen={open}
            setDialogOpen={setOpen}
          />
          <DialogClose asChild>
            <CancelButton data-testid="closeTeamsModalBtn">Close</CancelButton>
          </DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};
