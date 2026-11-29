import { History, Info } from 'lucide-react';
import type { ReactNode } from 'react';
import { TeamPopover } from '~/components/team';
import { TeamTable } from '~/components/team/teamTable/teamTable';
import { Badge } from '~/components/ui/badge';
import { SecondaryButton } from '~/components/ui/buttons';
import { UserAvatar } from '~/components/user/UserAvatar';
import { pinnedTeamName, toDisplayTeam } from '~/features/team-states/view';
import { cn } from '~/lib/utils';
import { useReturnToLive } from './context';
import {
  personName,
  personRef,
  pinnedTeamFor,
  recordedPickOrder,
  recordedShuffleOrder,
  selectDraftTeams,
  unreadableTeamIds,
  type DraftDisplayContext,
  type UnavailableReason,
} from './selection';

export type PinnedContext = Extract<DraftDisplayContext, { mode: 'pinned' }>;

const MAX_RECORDED_PICKS = 8;

const getOrdinal = (n: number): string => {
  const s = ['th', 'st', 'nd', 'rd'];
  const v = n % 100;
  return n + (s[(v - 20) % 10] || s[v] || s[0]);
};

export function LiveOnlyNotice({ children }: { children: ReactNode }) {
  return (
    <p
      className="flex items-center gap-2 rounded-md border border-border bg-muted/30 p-2 text-xs text-muted-foreground"
      data-testid="live-only-notice"
    >
      <Info className="h-3.5 w-3.5 shrink-0" aria-hidden />
      <span>{children}</span>
    </p>
  );
}

export function HistoryLoadingNotice() {
  return (
    <p className="p-4 text-center text-sm text-muted-foreground" role="status">
      Loading recorded draft history…
    </p>
  );
}

export function HistoricalUnavailableNotice({
  reason,
  pickNumber,
}: {
  reason: UnavailableReason;
  pickNumber: number | null;
}) {
  const returnToLive = useReturnToLive();
  const heading =
    pickNumber != null
      ? `Pick ${pickNumber} · Historical team state unavailable`
      : 'Historical team state unavailable';
  return (
    <div
      className="flex flex-col items-center gap-2 rounded-lg border border-border p-4 text-center"
      role="status"
      data-testid="history-unavailable"
    >
      <h3 className="text-sm font-semibold">{heading}</h3>
      <p className="text-sm text-muted-foreground">
        {reason === 'unavailable_pre_capture'
          ? "This pick predates team-state capture. Today's roster is not its history."
          : 'This recorded draft state is not available to you.'}
      </p>
      <SecondaryButton size="sm" onClick={returnToLive}>
        View current teams
      </SecondaryButton>
    </div>
  );
}

/** Non-live states share one place for their notice; live renders `live`. */
export function HistoricalFallback({
  context,
  children,
}: {
  context: Exclude<DraftDisplayContext, { mode: 'live' | 'pinned' }>;
  children?: ReactNode;
}) {
  if (context.mode === 'loading') return <HistoryLoadingNotice />;
  return (
    <>
      <HistoricalUnavailableNotice
        reason={context.reason}
        pickNumber={context.pickNumber}
      />
      {children}
    </>
  );
}

function RevisionBadge({ revision }: { revision: number }) {
  return (
    <Badge variant="outline" className="text-[10px]">
      <History className="mr-1 h-3 w-3" aria-hidden />
      Historical · state {revision}
    </Badge>
  );
}

export function PinnedCurrentTeam({ context }: { context: PinnedContext }) {
  const checkpoint = context.checkpoint;
  const ref = pinnedTeamFor(context, checkpoint.drafting_team_id);
  const team = ref ? toDisplayTeam(ref.state) : null;
  return (
    <div
      className="flex-1 flex flex-col gap-2 overflow-visible"
      data-testid="pinned-current-team"
    >
      <div className="flex flex-wrap items-center justify-center gap-2 lg:justify-start">
        <h3 className="text-xs md:text-sm font-medium text-muted-foreground">
          {team ? pinnedTeamName(team) : 'No drafting team at this checkpoint'}
        </h3>
        {team && <RevisionBadge revision={team.revision} />}
      </div>
      {checkpoint.picker_id != null && (
        <p className="text-xs text-muted-foreground text-center lg:text-left">
          Picked by {personName(context.people, checkpoint.picker_id)}
          {checkpoint.choice_id != null &&
            ` · chose ${personName(context.people, checkpoint.choice_id)}`}
        </p>
      )}
      {team ? (
        <TeamTable pinned={team} compact />
      ) : checkpoint.drafting_team_id != null ? (
        <p className="text-sm text-muted-foreground">
          This team's recorded state is not available to you.
        </p>
      ) : null}
    </div>
  );
}

export function PinnedDraftTeams({ context }: { context: PinnedContext }) {
  const refs = selectDraftTeams(context).filter((r) => r.mode === 'pinned');
  const hidden = unreadableTeamIds(context.checkpoint);
  return (
    <section
      aria-label="Recorded teams at this checkpoint"
      className="flex flex-col gap-2"
      data-testid="pinned-draft-teams"
    >
      <h3 className="text-xs md:text-sm font-medium text-muted-foreground">
        All teams at this checkpoint
      </h3>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
        {refs.map((ref) => {
          const team = toDisplayTeam(ref.state);
          return (
            <div
              key={ref.stateId}
              className="rounded-lg border border-border p-2"
              data-testid={`pinned-team-${team.teamIdentityId}`}
            >
              <div className="mb-1 flex flex-wrap items-center justify-between gap-1">
                <TeamPopover reference={ref}>
                  <span className="text-sm font-semibold hover:underline">
                    {pinnedTeamName(team)}
                  </span>
                </TeamPopover>
                <span className="text-xs text-muted-foreground">
                  Total {team.totalDraftMmr?.toLocaleString() ?? 'N/A'}
                </span>
              </div>
              <TeamTable pinned={team} compact />
            </div>
          );
        })}
        {hidden.map((teamId) => (
          <p
            key={teamId}
            className="rounded-lg border border-dashed border-border p-2 text-sm text-muted-foreground"
          >
            Team #{teamId}: recorded state not available to you.
          </p>
        ))}
      </div>
    </section>
  );
}

function CaptainFace({
  context,
  captainId,
  current,
}: {
  context: PinnedContext;
  captainId: number | null;
  current: boolean;
}) {
  const ref = personRef(context.people, captainId);
  return ref ? (
    <UserAvatar
      user={ref}
      size="lg"
      className={cn(
        'w-8 h-8 md:w-10 md:h-10 shrink-0',
        current && 'ring-2 ring-current-pick',
      )}
    />
  ) : (
    <div className="w-8 h-8 md:w-10 md:h-10 rounded-full bg-muted shrink-0" />
  );
}

const cardClass = (current: boolean, muted = false) =>
  cn(
    'flex flex-row md:flex-col items-center p-1 md:p-1.5 rounded-lg transition-all gap-1.5 md:gap-0 md:min-w-[70px]',
    muted
      ? 'bg-muted/20 border border-muted/50 opacity-50'
      : current
        ? 'bg-current-pick/15 border-2 border-current-pick'
        : 'bg-muted/30 border border-muted',
  );

export function PinnedPickOrder({ context }: { context: PinnedContext }) {
  if (context.checkpoint.draft_style === 'shuffle') {
    const statuses = recordedShuffleOrder(context);
    return (
      <div className="shrink-0">
        <h3 className="text-xs md:text-sm font-medium text-muted-foreground mb-2 md:mb-3 text-center lg:text-left">
          Recorded pick order
        </h3>
        <ol className="flex flex-row justify-center lg:justify-start gap-1 md:gap-1.5 flex-wrap">
          {statuses.map((status) => {
            const team = toDisplayTeam(status.team.state);
            return (
              <li
                key={status.team.stateId}
                data-testid={`recorded-order-${team.teamIdentityId}`}
                data-state-id={status.team.stateId}
              >
                <TeamPopover reference={status.team}>
                  <div className={cardClass(status.isPicking, status.isMaxed)}>
                    <Badge
                      variant="secondary"
                      className="text-[9px] md:text-[10px] px-1"
                    >
                      {status.isMaxed
                        ? 'DONE'
                        : status.isPicking
                          ? 'PICKED'
                          : getOrdinal(status.pickOrder)}
                    </Badge>
                    <CaptainFace
                      context={context}
                      captainId={team.captain?.pk ?? null}
                      current={status.isPicking}
                    />
                    <span className="text-[10px] font-medium truncate max-w-[65px]">
                      {pinnedTeamName(team)}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {status.totalMmr.toLocaleString()} · {status.picksMade}{' '}
                      picks
                    </span>
                  </div>
                </TeamPopover>
              </li>
            );
          })}
        </ol>
      </div>
    );
  }
  const picks = recordedPickOrder(
    context.checkpoint,
    context.states,
    MAX_RECORDED_PICKS,
  );
  return (
    <div className="shrink-0">
      <h3 className="text-xs md:text-sm font-medium text-muted-foreground mb-2 md:mb-3 text-center lg:text-left">
        Recorded pick order
      </h3>
      <ol className="flex flex-row justify-center lg:justify-start gap-1 md:gap-1.5 flex-wrap">
        {picks.map((pick) => {
          const team = pick.team ? toDisplayTeam(pick.team.state) : null;
          const body = (
            <div className={cardClass(pick.isThisPick)}>
              <Badge
                variant="secondary"
                className="text-[9px] md:text-[10px] px-1"
              >
                {pick.isThisPick ? 'PICKED' : `#${pick.round.pick_number}`}
              </Badge>
              <CaptainFace
                context={context}
                captainId={pick.round.captain_id}
                current={pick.isThisPick}
              />
              <span className="text-[10px] font-medium truncate max-w-[65px]">
                {personName(context.people, pick.round.captain_id)}
              </span>
              <span className="text-xs text-muted-foreground">
                {team
                  ? `${team.totalDraftMmr?.toLocaleString() ?? 'N/A'} · ${Math.max(team.roster.length - 1, 0)}/4`
                  : 'State unavailable'}
              </span>
            </div>
          );
          return (
            <li
              key={pick.round.round_id}
              data-testid={`recorded-pick-${pick.round.round_id}`}
              data-pick-number={pick.round.pick_number ?? ''}
            >
              {pick.team ? (
                <TeamPopover reference={pick.team}>{body}</TeamPopover>
              ) : (
                body
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
