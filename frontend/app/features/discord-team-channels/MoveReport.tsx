import { ChevronRight } from 'lucide-react';
import { UserAvatar } from '~/components/user/UserAvatar';
import { DisplayName } from '~/components/user/avatar';
import {
  channelOutcomeText,
  jobErrorText,
  moveDetailText,
  OUTCOME_TEXT,
} from './copy';
import type { JobStatus } from './schemas';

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

function counts(items: string[]): [string, number][] {
  const out = new Map<string, number>();
  for (const item of items) out.set(item, (out.get(item) ?? 0) + 1);
  return [...out.entries()];
}

export function MoveReport({ job }: { job: JobStatus }) {
  const summary = counts([
    ...job.moves.map((move) => OUTCOME_TEXT[move.outcome]),
    ...job.channels.map((channel) => channelOutcomeText(channel.outcome)),
  ])
    .map(([label, count]) => `${label} ${count}`)
    .join(' · ');

  return (
    <div
      className="flex flex-col gap-2 text-sm"
      data-testid="discord-team-channels-report"
    >
      <p className="text-muted-foreground" role="status" aria-live="polite">
        Last action: {JOB_TEXT[job.kind]} ({STATE_TEXT[job.state]})
        {summary && ` · ${summary}`}
      </p>
      {job.progress != null && job.total != null && (
        <p data-testid="discord-team-channels-progress">
          {job.progress} of {job.total} processed
        </p>
      )}
      {job.error && (
        <p className="text-destructive" role="alert">
          {jobErrorText(job.error)}
        </p>
      )}
      {job.channels.length > 0 && (
        <ul className="flex flex-col gap-1">
          {job.channels.map((channel, index) => (
            <li
              key={channel.record_id ?? index}
              data-testid={`discord-team-channels-report-channel-${channel.record_id ?? index}`}
            >
              {channel.name && `#${channel.name}: `}
              {channelOutcomeText(channel.outcome)}
              {channel.unclaimed_same_name &&
                ' · A same-named channel was left alone; DraftForge did not adopt it.'}
              {channel.unmute_failed.length > 0 && (
                <span className="text-warning">
                  {' '}
                  · Could not unmute {channel.unmute_failed.length} players;
                  unmute them in Discord.
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {job.moves.length > 0 && (
        <details className="group">
          <summary
            className="flex min-h-11 cursor-pointer list-none items-center gap-1 text-muted-foreground [&::-webkit-details-marker]:hidden"
            data-testid="discord-team-channels-report-players"
          >
            <ChevronRight
              className="size-4 transition-transform group-open:rotate-90"
              aria-hidden
            />
            Per-player report
          </summary>
          <ul className="mt-1 flex flex-col gap-1">
            {job.moves.map((move) => {
              const user = { pk: move.user_pk };
              return (
                <li
                  key={move.user_pk}
                  className="flex flex-wrap items-center gap-2"
                  data-testid={`discord-team-channels-report-user-${move.user_pk}`}
                >
                  <UserAvatar user={user} size="xs" />
                  <span>{DisplayName(user)}</span>
                  <span className="text-muted-foreground">
                    {OUTCOME_TEXT[move.outcome]}
                    {move.detail && ` (${moveDetailText(move.detail)})`}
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
