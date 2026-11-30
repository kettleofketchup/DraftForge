import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { toast } from 'sonner';
import {
  BrandSelect,
  BrandSelectContent,
  BrandSelectItem,
  BrandSelectTrigger,
  SelectValue,
} from '~/components/ui/brand-select';
import {
  DestructiveButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs/ConfirmDialog';
import { Label } from '~/components/ui/label';
import { Switch } from '~/components/ui/switch';
import { SERVER_MANAGEMENT_SECTION_ID } from './access';
import { errorText } from './copy';
import { MoveReport } from './MoveReport';
import {
  useDiscordJob,
  useTeamChannelAction,
  useTeamChannels,
  type TeamChannelActionVars,
} from './queries';
import { serverManagementKeys } from './queryKeys';
import {
  TERMINAL_JOB_STATES,
  type JobStatus,
  type TeamChannelRecord,
  type TeamChannelScope,
  type TeamChannelTeam,
} from './schemas';

const LIVE_RECORD_STATES: readonly TeamChannelRecord['state'][] = [
  'creating',
  'active',
  'pending_delete',
];

const RECORD_STATE_TEXT: Record<TeamChannelRecord['state'], string> = {
  creating: 'creating',
  active: 'created',
  pending_delete: 'removal scheduled',
  deleted: 'removed',
  missing: 'deleted in Discord',
  abandoned: 'could not be removed',
};

const ACTION_TEXT: Record<TeamChannelActionVars['action'], string> = {
  create: 'Creating team channels',
  remove: 'Removing team channels',
  move_to_teams: 'Moving players to team channels',
  move_to_lobby: 'Returning players to the lobby',
};

function isTerminal(job: JobStatus | null | undefined): boolean {
  return (
    !!job && (TERMINAL_JOB_STATES as readonly string[]).includes(job.state)
  );
}

function earliestCleanup(records: TeamChannelRecord[]): Date | null {
  const times = records
    .filter((r) => LIVE_RECORD_STATES.includes(r.state) && r.delete_after)
    .map((r) => new Date(r.delete_after!).getTime());
  return times.length ? new Date(Math.min(...times)) : null;
}

function TeamRow({
  team,
  record,
}: {
  team: TeamChannelTeam;
  record: TeamChannelRecord | undefined;
}) {
  const key = team.team_pk ?? team.event_team_pk ?? team.name;
  return (
    <li
      className="flex flex-wrap items-center gap-x-2 text-sm"
      data-testid={`discord-team-channels-team-${key}`}
    >
      <span className="font-medium">{team.name}</span>
      <span className="text-muted-foreground">· {team.size} slots ·</span>
      {record ? (
        <span>
          #{record.name}{' '}
          <span className="text-muted-foreground">
            {RECORD_STATE_TEXT[record.state]}
          </span>
        </span>
      ) : (
        <span className="text-muted-foreground">not created</span>
      )}
    </li>
  );
}

export function DiscordTeamChannelsPanel({
  scope,
  orgId,
  viewerIsOrgAdmin,
}: {
  scope: TeamChannelScope;
  orgId: number;
  viewerIsOrgAdmin: boolean;
}) {
  const qc = useQueryClient();
  const { data } = useTeamChannels(scope);
  const action = useTeamChannelAction(scope);
  const [jobId, setJobId] = useState<string | null>(null);
  const tracked = useDiscordJob(jobId);
  const [pickedCategory, setPickedCategory] = useState<string | null>(null);
  const [createLobby, setCreateLobby] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);

  const trackedDone = isTerminal(tracked.data);
  useEffect(() => {
    if (trackedDone)
      void qc.invalidateQueries({
        queryKey: serverManagementKeys.teamChannelsScope(scope.kind, scope.id),
      });
  }, [trackedDone, qc, scope.kind, scope.id]);

  if (!data || !data.enabled || !data.can_manage) return null;

  const job = tracked.data ?? data.job;
  const awaitingStatus = !!jobId && !tracked.data;
  const busy =
    action.isPending ||
    awaitingStatus ||
    (!!tracked.data && !isTerminal(tracked.data)) ||
    (!!data.job && !isTerminal(data.job));
  const categoryId =
    pickedCategory ??
    data.category_id ??
    data.categories[0]?.channel_id ??
    null;
  const category = data.categories.find((c) => c.channel_id === categoryId);
  const recordById = new Map(data.records.map((r) => [r.id, r]));
  const abandoned = data.records.filter((r) => r.state === 'abandoned');
  const cleanup = earliestCleanup(data.records);
  const scopeLabel = scope.kind === 'tournament' ? 'tournament' : 'event';

  const run = async (vars: TeamChannelActionVars) => {
    try {
      const accepted = await action.mutateAsync(vars);
      setJobId(accepted.job_id);
      toast.success(`${ACTION_TEXT[vars.action]}…`);
    } catch (err) {
      toast.error(errorText(err, 'Discord action failed'));
    }
  };

  return (
    <section
      className="flex w-full flex-col gap-3 rounded-lg border border-border bg-base-800 p-4"
      data-testid="discord-team-channels"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">Discord voice channels</h3>
        {data.categories.length > 0 && (
          <BrandSelect
            value={categoryId ?? undefined}
            onValueChange={setPickedCategory}
            disabled={busy}
          >
            <BrandSelectTrigger
              className="w-full sm:w-64"
              data-testid="discord-team-channels-category"
              aria-label="Category"
            >
              <SelectValue placeholder="Pick a category" />
            </BrandSelectTrigger>
            <BrandSelectContent>
              {data.categories.map((c) => (
                <BrandSelectItem key={c.id} value={c.channel_id}>
                  {c.name}
                </BrandSelectItem>
              ))}
            </BrandSelectContent>
          </BrandSelect>
        )}
      </div>

      {category && !category.lobby_channel_id && (
        <div className="flex items-center gap-2">
          <Switch
            id="discord-team-channels-lobby"
            checked={createLobby}
            onCheckedChange={setCreateLobby}
            disabled={busy}
            data-testid="discord-team-channels-lobby-checkbox"
          />
          <Label htmlFor="discord-team-channels-lobby">
            Also create a lobby channel
          </Label>
        </div>
      )}

      <ul className="flex flex-col gap-1">
        {data.teams.map((team) => (
          <TeamRow
            key={team.team_pk ?? team.event_team_pk ?? team.name}
            team={team}
            record={
              team.record_id == null
                ? undefined
                : recordById.get(team.record_id)
            }
          />
        ))}
      </ul>

      <div className="flex flex-wrap gap-2">
        <PrimaryButton
          disabled={busy || !categoryId}
          onClick={() =>
            categoryId &&
            void run({
              action: 'create',
              body: {
                category_id: categoryId,
                create_lobby: !category?.lobby_channel_id && createLobby,
              },
            })
          }
          data-testid="discord-team-channels-create"
        >
          Create team channels
        </PrimaryButton>
        <SecondaryButton
          disabled={busy}
          onClick={() => void run({ action: 'move_to_teams' })}
          data-testid="discord-team-channels-move-teams"
        >
          Move players to team channels
        </SecondaryButton>
        <SecondaryButton
          disabled={busy || !data.lobby}
          onClick={() => void run({ action: 'move_to_lobby' })}
          data-testid="discord-team-channels-move-lobby"
        >
          Return to lobby
        </SecondaryButton>
        <DestructiveButton
          disabled={busy}
          onClick={() => setConfirmRemove(true)}
          data-testid="discord-team-channels-remove"
        >
          Remove team channels
        </DestructiveButton>
      </div>

      {!data.lobby && (
        <p
          className="text-sm text-muted-foreground"
          data-testid="discord-team-channels-no-lobby"
        >
          {viewerIsOrgAdmin ? (
            <Link
              className="text-primary underline"
              to={`/organizations/${orgId}?settings=${SERVER_MANAGEMENT_SECTION_ID}`}
            >
              Pick a lobby channel in Server management
            </Link>
          ) : (
            "Ask an org admin to pick a lobby channel, or create team channels with 'Also create a lobby channel' ticked."
          )}
        </p>
      )}

      {(data.in_progress || cleanup) && (
        <p
          className="text-sm text-muted-foreground"
          data-testid="discord-team-channels-cleanup"
        >
          {data.in_progress
            ? `Kept while the ${scopeLabel} is in progress.`
            : `Removed automatically after ${cleanup!.toLocaleString()}, only when empty.`}
        </p>
      )}

      {abandoned.length > 0 && (
        <ul className="flex flex-col gap-1 text-sm">
          {abandoned.map((r) => (
            <li
              key={r.id}
              className="text-warning"
              data-testid={`discord-team-channels-abandoned-${r.id}`}
            >
              #{r.name} could not be removed (occupied); remove it in Discord
              when empty.
            </li>
          ))}
        </ul>
      )}

      {job && <MoveReport job={job} />}

      <ConfirmDialog
        open={confirmRemove}
        onOpenChange={setConfirmRemove}
        title="Remove team channels?"
        description="DraftForge deletes the voice channels it created for these teams. Occupied channels are retried later."
        confirmLabel="Remove"
        variant="destructive"
        onConfirm={() => {
          setConfirmRemove(false);
          void run({ action: 'remove' });
        }}
        confirmTestId="discord-team-channels-remove-confirm"
      />
    </section>
  );
}
