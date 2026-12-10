import { Dices } from 'lucide-react';
import { Badge } from '~/components/ui/badge';
import { pinnedTeamName, toDisplayTeam } from '~/features/team-states/view';
import {
  checkpointLabel,
  personName,
  pinnedTeamFor,
  recordedPool,
  type PinnedContext,
} from './selection';

/** Who picked whom at a recorded pick, for which team, and the picked player's recorded rating. */
export function RecordedPickSummary({ context }: { context: PinnedContext }) {
  const checkpoint = context.checkpoint;
  const isPick =
    checkpoint.kind === 'pick_committed' && checkpoint.choice_id != null;
  const round = checkpoint.rounds.find(
    (r) => r.round_id === checkpoint.round_id,
  );
  const ref = pinnedTeamFor(context, checkpoint.drafting_team_id);
  const teamName = ref
    ? pinnedTeamName(toDisplayTeam(ref.state))
    : checkpoint.drafting_team_id != null
      ? `Team #${checkpoint.drafting_team_id}`
      : null;
  const pool = recordedPool(context);
  const rating =
    isPick && pool.status === 'recorded'
      ? pool.rows.find((r) => r.picked)?.rating
      : undefined;
  const phase =
    checkpoint.pick_phase != null ? ` · Phase ${checkpoint.pick_phase}` : '';

  return (
    <div
      className="flex flex-col gap-1 text-center text-xs text-muted-foreground lg:text-left"
      data-testid="recorded-pick-summary"
    >
      <p className="font-medium text-foreground">
        {isPick
          ? `Pick ${checkpoint.pick_number ?? '?'}${phase}`
          : checkpointLabel(checkpoint)}
      </p>
      {isPick && (
        <p className="break-words [overflow-wrap:anywhere]">
          {personName(context.people, checkpoint.picker_id)} picked{' '}
          <span className="font-medium text-foreground">
            {personName(context.people, checkpoint.choice_id)}
          </span>
          {teamName && ` for ${teamName}`}
        </p>
      )}
      {(rating !== undefined || round?.was_tie) && (
        <div className="flex flex-wrap items-center justify-center gap-2 lg:justify-start">
          {rating !== undefined && (
            <span className="tabular-nums">Recorded draft MMR {rating}</span>
          )}
          {isPick && round?.was_tie && (
            <Badge variant="outline">
              <Dices aria-hidden />
              Won tie roll
            </Badge>
          )}
        </div>
      )}
    </div>
  );
}
