import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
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
import { useUserStore } from '~/store/userStore';
import { ACTION_TEXT, errorText, jobErrorText } from './copy';
import { MoveReport } from './MoveReport';
import {
  useChannelAccess,
  useDiscordJob,
  useTeamChannelAction,
  useTeamChannels,
  type TeamChannelActionVars,
} from './queries';
import { teamChannelKeys } from './queryKeys';
import {
  isTerminalJob,
  type TeamChannelRecord,
  type TeamChannelScope,
  type TeamChannelTeam,
} from './schemas';

/** Org settings section id of the server-management UI (`SERVER_MANAGEMENT_SECTION_ID`). */
export const SERVER_MANAGEMENT_SETTINGS = 'discord-server-management';

/** 44px at every width; brand buttons otherwise drop to 36px from `sm`. */
export const TOUCH_TARGET = 'min-h-11 sm:min-h-11';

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
  const linked = team.members.filter((m) => m.linked).length;
  return (
    <li
      className="flex flex-wrap items-center gap-x-2 text-sm"
      data-testid={`discord-team-channels-team-${key}`}
    >
      <span className="font-medium">{team.name}</span>
      <span className="text-muted-foreground">
        · {team.size} slots · {linked} of {team.members.length} linked ·
      </span>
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

interface DiscordTeamChannelsPanelProps {
  scope: TeamChannelScope;
  orgId: number | null | undefined;
  /** The event payload's `can_manage_discord_channels`; tournaments read their viewer flags. */
  canManage?: boolean;
  /** Drop the no-lobby note's settings link when the host already links there. */
  hideSettingsLink?: boolean;
}

/** Team voice channels for one tournament or event; renders only for server-approved managers. */
export function DiscordTeamChannelsPanel(props: DiscordTeamChannelsPanelProps) {
  const viewerPk = useUserStore((state) => state.currentUser?.pk ?? 0);
  return (
    <TeamChannelsPanel
      key={`${props.scope.kind}:${props.scope.id}:${viewerPk}`}
      {...props}
    />
  );
}

function TeamChannelsPanel({
  scope,
  orgId,
  canManage,
  hideSettingsLink = false,
}: DiscordTeamChannelsPanelProps) {
  const qc = useQueryClient();
  const { allowed } = useChannelAccess(scope, canManage);
  const { data, error } = useTeamChannels(scope, allowed);
  const action = useTeamChannelAction(scope);
  const [jobId, setJobId] = useState<string | null>(null);
  const tracked = useDiscordJob(jobId);
  const [pickedCategory, setPickedCategory] = useState<string | null>(null);
  const [createLobby, setCreateLobby] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);

  const serverJobId = data?.job?.job_id;
  const trackedDone = isTerminalJob(tracked.data);
  useEffect(() => {
    if (serverJobId && serverJobId !== jobId && (!jobId || trackedDone))
      setJobId(serverJobId);
  }, [serverJobId, jobId, trackedDone]);

  const doneJobId = trackedDone ? jobId : null;
  const refreshed = useRef<string | null>(null);
  const { kind, id } = scope;
  useEffect(() => {
    if (!doneJobId || refreshed.current === doneJobId) return;
    refreshed.current = doneJobId;
    void qc.invalidateQueries({
      queryKey: teamChannelKeys.scope({ kind, id }),
    });
  }, [doneJobId, qc, kind, id]);

  if (!allowed) return null;
  if (!data) {
    return error ? (
      <p
        className="text-sm text-destructive"
        role="alert"
        data-testid="discord-team-channels-error"
      >
        Discord voice channels could not be loaded:{' '}
        {errorText(error, 'try again shortly.')}
      </p>
    ) : null;
  }
  if (!data.enabled || !data.can_manage) return null;

  const job =
    data.job && !isTerminalJob(data.job)
      ? data.job
      : (tracked.data ?? data.job);
  const busy =
    action.isPending ||
    (!!jobId && !tracked.data && !tracked.error) ||
    (!!tracked.data && !isTerminalJob(tracked.data)) ||
    (!!data.job && !isTerminalJob(data.job));
  const categoryId =
    pickedCategory ??
    data.category_id ??
    data.categories[0]?.channel_id ??
    null;
  const category = data.categories.find((c) => c.channel_id === categoryId);
  const recordById = new Map(data.records.map((r) => [r.id, r]));
  const abandoned = data.records.filter((r) => r.state === 'abandoned');
  const cleanup = earliestCleanup(data.records);
  const scopeLabel = data.scope_kind === 'tournament' ? 'tournament' : 'event';

  const run = async (vars: TeamChannelActionVars) => {
    try {
      const accepted = await action.mutateAsync(vars);
      setJobId(accepted.job_id);
      toast.info(`${ACTION_TEXT[vars.action]}: queued`);
    } catch (err) {
      toast.error(errorText(err));
    }
  };

  return (
    <section
      className="flex w-full flex-col gap-3 rounded-lg border border-border bg-base-800 p-4"
      data-testid="discord-team-channels"
      aria-labelledby="discord-team-channels-title"
      aria-busy={busy}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="discord-team-channels-title" className="font-semibold">
          Discord voice channels
        </h3>
        {data.categories.length > 0 && (
          <BrandSelect
            value={categoryId ?? undefined}
            onValueChange={setPickedCategory}
            disabled={busy}
          >
            <BrandSelectTrigger
              className="min-h-11 w-full sm:w-64"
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

      {data.categories.length === 0 && (
        <p
          className="text-sm text-muted-foreground"
          data-testid="discord-team-channels-no-category"
        >
          No managed category yet. An org admin can add one in Server
          management.
        </p>
      )}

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
          // eslint-disable-next-line draftforge/no-button-size-override -- tablet touch target
          className={TOUCH_TARGET}
          disabled={busy || !category}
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
          // eslint-disable-next-line draftforge/no-button-size-override -- tablet touch target
          className={TOUCH_TARGET}
          disabled={busy}
          onClick={() => void run({ action: 'move_to_teams' })}
          data-testid="discord-team-channels-move-teams"
        >
          Move players to team channels
        </SecondaryButton>
        <SecondaryButton
          // eslint-disable-next-line draftforge/no-button-size-override -- tablet touch target
          className={TOUCH_TARGET}
          disabled={busy || !data.lobby}
          onClick={() => void run({ action: 'move_to_lobby' })}
          data-testid="discord-team-channels-move-lobby"
        >
          Return to lobby
        </SecondaryButton>
        <DestructiveButton
          // eslint-disable-next-line draftforge/no-button-size-override -- tablet touch target
          className={TOUCH_TARGET}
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
          No lobby channel. An org admin can pick one in{' '}
          {orgId && !hideSettingsLink ? (
            <Link
              className="inline-flex min-h-11 items-center text-primary underline"
              to={`/organizations/${orgId}?settings=${SERVER_MANAGEMENT_SETTINGS}`}
            >
              Server management
            </Link>
          ) : (
            'Server management'
          )}
          , or tick &lsquo;Also create a lobby channel&rsquo; when creating team
          channels.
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
              #{r.name} could not be removed; remove it in Discord when empty.
              {r.last_error && ` ${jobErrorText(r.last_error)}`}
            </li>
          ))}
        </ul>
      )}

      {tracked.error && (
        <p
          className="text-sm text-destructive"
          role="alert"
          data-testid="discord-team-channels-job-error"
        >
          Could not read the action status: {errorText(tracked.error)}
          <SecondaryButton
            onClick={() => void tracked.refetch()}
            data-testid="discord-team-channels-retry-job"
          >
            Retry status
          </SecondaryButton>
        </p>
      )}

      {job && <MoveReport job={job} />}

      <ConfirmDialog
        open={confirmRemove}
        onOpenChange={setConfirmRemove}
        title="Remove team channels?"
        description="DraftForge deletes only the voice channels it created for these teams. Occupied channels are kept and retried later; other channels and roles are not touched."
        confirmLabel="Remove"
        variant="destructive"
        onConfirm={() => {
          setConfirmRemove(false);
          void run({ action: 'remove' });
        }}
        confirmTestId="discord-team-channels-remove-confirm"
        largeTouchTargets
      />
    </section>
  );
}
