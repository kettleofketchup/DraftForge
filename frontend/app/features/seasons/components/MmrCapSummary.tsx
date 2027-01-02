import { Badge } from '~/components/ui/badge';
import { playerAboveMmrCap, totalMmrOverBy } from '../format';
import type { SeasonTeamOut } from '../schemas';
import { TONE_CLASS } from '../statusTone';

interface Props {
  team: SeasonTeamOut;
  testIdPrefix: string;
}

function totalLine(team: SeasonTeamOut): string | null {
  const { total_mmr: total, team_mmr_total_cap: cap } = team;
  if (total !== null && cap !== null) return `Team MMR ${total} / ${cap}`;
  if (total !== null) return `Team MMR ${total}`;
  if (cap !== null) return `Team MMR cap ${cap}`;
  return null;
}

function playerLine(team: SeasonTeamOut): string | null {
  const { max_member_mmr: highest, player_mmr_cap: cap } = team;
  if (cap !== null && highest !== null)
    return `Player cap ${cap} (highest ${highest})`;
  if (cap !== null) return `Player cap ${cap}`;
  if (highest !== null) return `Highest ${highest}`;
  return null;
}

/** Team MMR against its caps; shows only the values the server returned. */
export function MmrCapSummary({ team, testIdPrefix }: Props) {
  const total = totalLine(team);
  const player = playerLine(team);
  const overBy = totalMmrOverBy(team);
  const playerOver = playerAboveMmrCap(team);
  const unknown = team.mmr_unknown_count ?? 0;
  if (!total && !player && unknown === 0) return null;
  return (
    <div
      className="flex flex-col gap-1 text-sm tabular-nums text-muted-foreground"
      data-testid={`${testIdPrefix}-mmr-summary`}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {total && (
          <span
            className="inline-flex items-center gap-2"
            data-testid={`${testIdPrefix}-mmr-total`}
          >
            {total}
            {overBy !== null && (
              <Badge variant="outline" className={TONE_CLASS.error}>
                Over by {overBy}
              </Badge>
            )}
          </span>
        )}
        {team.average_mmr !== null && <span>Avg {team.average_mmr}</span>}
        {player && (
          <span
            className="inline-flex items-center gap-2"
            data-testid={`${testIdPrefix}-mmr-player`}
          >
            {player}
            {playerOver && (
              <Badge variant="outline" className={TONE_CLASS.error}>
                Player above cap
              </Badge>
            )}
          </span>
        )}
      </div>
      {unknown > 0 && (
        <span>
          {unknown === 1
            ? '1 member has no MMR (counted as 0)'
            : `${unknown} members have no MMR (counted as 0)`}
        </span>
      )}
    </div>
  );
}
