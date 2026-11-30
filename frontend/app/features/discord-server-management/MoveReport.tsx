import { UserAvatar } from '~/components/user/UserAvatar';
import { DisplayName } from '~/components/user/avatar';
import type { JobStatus, MoveOutcome } from './schemas';

type Outcome = MoveOutcome['outcome'];

const OUTCOME_TEXT: Record<Outcome, string> = {
  moved: 'Moved',
  not_in_voice: 'Not in voice',
  not_in_guild: 'Not in the server',
  outside_category: 'Outside category',
  no_discord: 'No linked Discord',
  no_team_channel: 'No team channel',
  no_lobby: 'No lobby',
  bot_cannot_move_here: 'Bot cannot move here',
  failed: 'Failed',
};

const CHANNEL_OUTCOME_TEXT: Record<string, string> = {
  created: 'Created',
  existing: 'Already there',
  deleted: 'Removed',
  missing: 'Already gone',
  occupied: 'Occupied, retrying later',
  failed: 'Failed',
};

const JOB_TEXT: Record<JobStatus['kind'], string> = {
  create: 'Create team channels',
  remove: 'Remove team channels',
  move_to_teams: 'Move players to team channels',
  move_to_lobby: 'Return to lobby',
};

const STATE_TEXT: Record<JobStatus['state'], string> = {
  queued: 'queued',
  running: 'running',
  done: 'done',
  partial: 'partly done',
  failed: 'failed',
};

function counts<T extends string>(items: T[]): [T, number][] {
  const out = new Map<T, number>();
  for (const item of items) out.set(item, (out.get(item) ?? 0) + 1);
  return [...out.entries()];
}

export function MoveReport({ job }: { job: JobStatus }) {
  const moveCounts = counts(job.moves.map((m) => m.outcome));
  const channelCounts = counts(job.channels.map((c) => c.outcome));
  const summary = [
    ...moveCounts.map(([o, n]) => `${OUTCOME_TEXT[o]} ${n}`),
    ...channelCounts.map(([o, n]) => `${CHANNEL_OUTCOME_TEXT[o] ?? o} ${n}`),
  ].join(' · ');

  return (
    <div
      className="flex flex-col gap-1 text-sm"
      data-testid="discord-team-channels-report"
    >
      <p className="text-muted-foreground">
        Last action: {JOB_TEXT[job.kind]} ({STATE_TEXT[job.state]})
        {summary && ` · ${summary}`}
      </p>
      {job.error && <p className="text-error">{job.error}</p>}
      {job.moves.length > 0 && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">
            Who
          </summary>
          <ul className="mt-1 flex flex-col gap-1">
            {job.moves.map((m) => {
              const user = { pk: m.user_pk };
              return (
                <li
                  key={m.user_pk}
                  className="flex items-center gap-2"
                  data-testid={`discord-team-channels-report-user-${m.user_pk}`}
                >
                  <UserAvatar user={user} size="xs" />
                  <span>{DisplayName(user)}</span>
                  <span className="text-muted-foreground">
                    {OUTCOME_TEXT[m.outcome]}
                    {m.detail && ` (${m.detail})`}
                  </span>
                </li>
              );
            })}
          </ul>
        </details>
      )}
    </div>
  );
}
