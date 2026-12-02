import { AlertTriangle } from 'lucide-react';
import { TeamPopover } from '~/components/team';
import { Badge } from '~/components/ui/badge';
import { Card } from '~/components/ui/card';
import { UserAvatar } from '~/components/user/UserAvatar';
import { useDraftDisplayContext } from '~/features/draft-history/context';
import {
  HistoricalFallback,
  type PinnedContext,
} from '~/features/draft-history/PinnedDraftViews';
import { recordedShuffleOrder } from '~/features/draft-history/selection';
import { pinnedTeamName, toDisplayTeam } from '~/features/team-states/view';
import { DisplayName, type TeamType, type UserType } from '~/index';
import { cn } from '~/lib/utils';
import { useUserStore } from '~/store/userStore';
import type { DraftRoundType } from '../types';

const MAX_TEAM_SIZE = 5;

interface TeamPickStatus {
  team: TeamType;
  totalMmr: number;
  picksMade: number;
  pickOrder: number;
  isMaxed: boolean;
  hasMissingMmr: boolean;
}

function PinnedShufflePickOrder({ context }: { context: PinnedContext }) {
  return (
    <div className="mb-4">
      <h3 className="text-sm font-medium text-muted-foreground mb-2 text-center">
        Recorded pick order
      </h3>
      <div className="flex gap-2 overflow-x-auto pb-2 justify-center items-stretch">
        {recordedShuffleOrder(context)
          .filter((status) => !status.isMaxed)
          .map((status) => {
            const team = toDisplayTeam(status.team.state);
            return (
              <TeamPopover key={status.team.stateId} reference={status.team}>
                <Card
                  data-testid={`shuffle-recorded-${team.teamIdentityId}`}
                  data-state-id={status.team.stateId}
                  className={cn(
                    'flex-shrink-0 p-3 min-w-[140px] h-full',
                    status.isPicking
                      ? 'border-current-pick border-2 bg-current-pick/15'
                      : 'border-muted',
                  )}
                >
                  <div className="flex flex-col gap-1 items-center">
                    <span className="font-medium text-sm truncate text-center">
                      {pinnedTeamName(team)}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {status.totalMmr.toLocaleString()} MMR
                    </span>
                    <span className="text-xs">{status.picksMade} picks</span>
                    {status.isPicking && (
                      <Badge variant="default" className="mt-1 text-xs">
                        PICKED
                      </Badge>
                    )}
                  </div>
                </Card>
              </TeamPopover>
            );
          })}
      </div>
    </div>
  );
}

export const ShufflePickOrder: React.FC = () => {
  const context = useDraftDisplayContext();
  if (context.mode === 'pinned')
    return <PinnedShufflePickOrder context={context} />;
  if (context.mode !== 'live') return <HistoricalFallback context={context} />;
  return <LiveShufflePickOrder />;
};

const LiveShufflePickOrder: React.FC = () => {
  const tournament = useUserStore((state) => state.tournament);
  const draft = useUserStore((state) => state.draft);
  const curDraftRound = useUserStore((state) => state.curDraftRound);

  const getTeamMmr = (team: TeamType): number => {
    let total = team.captain?.mmr || 0;
    team.members?.forEach((member: UserType) => {
      if (member.pk !== team.captain?.pk) {
        total += member.mmr || 0;
      }
    });
    return total;
  };

  const isTeamMaxed = (team: TeamType): boolean => {
    return (team.members?.length || 0) >= MAX_TEAM_SIZE;
  };

  const getTeamPickStatus = (): TeamPickStatus[] => {
    const teams = tournament?.teams || [];

    const statuses = teams.map((team) => {
      const totalMmr = getTeamMmr(team);
      const isMaxed = isTeamMaxed(team);
      const hasMissingMmr = !team.captain?.mmr || team.captain.mmr === 0;

      const picksMade =
        draft?.draft_rounds?.filter(
          (r: DraftRoundType) => r.choice && r.captain?.pk === team.captain?.pk,
        ).length || 0;

      return {
        team,
        totalMmr,
        picksMade,
        pickOrder: 0,
        isMaxed,
        hasMissingMmr,
      };
    });

    // Sort by MMR (lowest first) for pick order
    statuses.sort((a, b) => a.totalMmr - b.totalMmr);

    // Only assign pick order to non-maxed teams
    let orderCounter = 1;
    statuses.forEach((s) => {
      if (!s.isMaxed) {
        s.pickOrder = orderCounter++;
      } else {
        s.pickOrder = 0; // Maxed teams have no pick order
      }
    });

    return statuses;
  };

  const getPickDelta = (
    picksMade: number,
    allStatuses: TeamPickStatus[],
  ): string => {
    const activeStatuses = allStatuses.filter((s) => !s.isMaxed);
    if (activeStatuses.length === 0) return '0';

    const avgPicks =
      activeStatuses.reduce((sum, s) => sum + s.picksMade, 0) /
      activeStatuses.length;
    const delta = picksMade - avgPicks;

    if (delta > 0.5) return `+${Math.round(delta)}`;
    if (delta < -0.5) return `${Math.round(delta)}`;
    return '0';
  };

  const isCurrentPicker = (team: TeamType): boolean => {
    return curDraftRound?.captain?.pk === team.captain?.pk;
  };

  const statuses = getTeamPickStatus();
  const activeStatuses = statuses.filter((s) => !s.isMaxed);
  const captainsWithMissingMmr = statuses.filter(
    (s) => s.hasMissingMmr && !s.isMaxed,
  );

  return (
    <div className="mb-4">
      <h3 className="text-sm font-medium text-muted-foreground mb-2 text-center">
        Pick Order
      </h3>

      {/* Warning for captains with missing MMR */}
      {captainsWithMissingMmr.length > 0 && (
        <div className="mb-3 p-2 bg-error/10 border border-error rounded-lg">
          <div className="flex items-center gap-2 text-error text-sm">
            <AlertTriangle className="h-4 w-4" />
            <span>
              {captainsWithMissingMmr
                .map((s) =>
                  s.team.captain ? DisplayName(s.team.captain) : 'Unknown',
                )
                .join(', ')}
              {captainsWithMissingMmr.length === 1 ? ' has' : ' have'} no MMR
              set
            </span>
          </div>
        </div>
      )}

      <div className="flex gap-2 overflow-x-auto pb-2 justify-center items-stretch">
        {activeStatuses.map((status) => {
          const captainUsername = status.team.captain?.username || 'unknown';
          return (
            <TeamPopover key={status.team.pk} team={status.team}>
              <Card
                data-id={`captain-card-${captainUsername}`}
                className={cn(
                  'flex-shrink-0 p-3 min-w-[140px] h-full',
                  isCurrentPicker(status.team)
                    ? 'border-current-pick border-2 bg-current-pick/15'
                    : 'border-muted',
                )}
              >
                <div className="flex flex-col gap-1 items-center">
                  {status.team.captain ? (
                    <>
                      {/* Captain avatar */}
                      <UserAvatar
                        user={status.team.captain}
                        size="lg"
                        className="hover:ring-2 hover:ring-primary transition-all"
                      />

                      {/* Captain name */}
                      <span className="font-medium text-sm truncate text-center hover:text-primary transition-colors">
                        {status.team.captain
                          ? DisplayName(status.team.captain)
                          : 'Unknown'}
                      </span>
                    </>
                  ) : (
                    <>
                      <div className="w-10 h-10 rounded-full bg-muted" />
                      <span className="font-medium text-sm truncate text-center text-muted-foreground">
                        No Captain
                      </span>
                    </>
                  )}

                  <span className="text-xs text-muted-foreground">
                    {status.totalMmr.toLocaleString()} MMR
                  </span>

                  <div className="flex items-center gap-2 text-xs">
                    <span>{status.picksMade} picks</span>
                    <span
                      className={cn(
                        parseInt(getPickDelta(status.picksMade, statuses)) < 0
                          ? 'text-error'
                          : parseInt(getPickDelta(status.picksMade, statuses)) >
                              0
                            ? 'text-success'
                            : 'text-muted-foreground',
                      )}
                    >
                      {getPickDelta(status.picksMade, statuses)}
                    </span>
                  </div>

                  {/* Always reserve space for the badge to maintain equal heights */}
                  <Badge
                    variant="default"
                    className={cn(
                      'mt-1 text-xs',
                      isCurrentPicker(status.team)
                        ? 'bg-current-pick text-current-pick-foreground'
                        : 'invisible',
                    )}
                  >
                    PICKING
                  </Badge>
                </div>
              </Card>
            </TeamPopover>
          );
        })}
      </div>
    </div>
  );
};
