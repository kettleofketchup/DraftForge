import { Lock } from 'lucide-react';
import { useState } from 'react';
import { toast } from 'sonner';
import { RosterStatusBadge } from '~/components/team/manage/RosterStatusBadge';
import { RemoveIconButton, SecondaryButton } from '~/components/ui/buttons';
import { ConfirmDialog, FormDialog } from '~/components/ui/dialogs';
import { Input } from '~/components/ui/input';
import { Label } from '~/components/ui/label';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';
import {
  toastSeasonError,
  useAddMember,
  useChangeRole,
  useRemoveMember,
  useRenameTeam,
} from '../mutations';
import { canPickMembers } from '../permissions';
import {
  TEAM_NAME_MAX,
  type EligibleUserOut,
  type MemberRef,
  type MemberRole,
  type SeasonDetail,
  type SeasonTeamOut,
} from '../schemas';
import { EligibleUserPicker } from './EligibleUserPicker';
import { MmrCapSummary } from './MmrCapSummary';
import { RoleSelect } from './RoleSelect';
import { DELETED_USER, MemberMmr, RosterList } from './RosterList';
import { SeasonStatusBadge } from './SeasonStatusBadge';

export const REAPPROVAL_WARNING =
  'The team is approved. Changing it sends it back to a league admin for approval.';

interface Props {
  season: SeasonDetail;
  team: SeasonTeamOut;
}

interface PendingChange {
  title: string;
  run: () => Promise<void>;
}

/** The captain's roster editor: add, remove, change roles and rename until the roster locks. */
export function RosterEditor({ season, team }: Props) {
  const locked = season.viewer.roster_locked;
  const add = useAddMember(season);
  const remove = useRemoveMember(season);
  const changeRole = useChangeRole(season);
  const rename = useRenameTeam(season);
  const [newRole, setNewRole] = useState<MemberRole>('player');
  const [pending, setPending] = useState<PendingChange | null>(null);
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(team.name);
  const [nameError, setNameError] = useState<string | null>(null);
  const members = team.members ?? [];
  const captainPk = team.captain?.pk;
  const busy =
    add.isPending ||
    remove.isPending ||
    changeRole.isPending ||
    rename.isPending;

  if (locked) {
    return (
      <div className="flex flex-col gap-2" data-testid="season-roster-editor">
        <SeasonStatusBadge
          kind="role"
          status="roster_locked"
          className="w-fit gap-1"
          data-testid="season-roster-lock"
        >
          <Lock className="size-3" aria-hidden />
        </SeasonStatusBadge>
        <p className="text-sm text-muted-foreground">
          Ask a league admin for roster changes.
        </p>
        <RosterList
          members={team.members}
          captainPk={captainPk}
          testIdPrefix="season-viewer-roster"
          team={team}
        />
      </div>
    );
  }

  const change = (title: string, run: () => Promise<void>) => {
    if (team.status === 'approved') setPending({ title, run });
    else void run();
  };

  const rosterName = (userId: number): string | null => {
    const found = members.find((m) => m.user?.pk === userId)?.user;
    return found ? DisplayName(found) : null;
  };

  const guarded =
    (
      fallback: string,
      fn: () => Promise<unknown>,
      ok: string,
      nameOf: (userId: number) => string | null = rosterName,
    ) =>
    async () => {
      try {
        await fn();
        toast.success(ok);
      } catch (err) {
        toastSeasonError(err, fallback, nameOf);
      }
    };

  const onAdd = (user: EligibleUserOut, ref: MemberRef) => {
    const label = DisplayName(user);
    change(
      `Add ${label}?`,
      guarded(
        'Could not add the member',
        () =>
          add.mutateAsync({
            teamId: team.pk,
            body: { ...ref, role: newRole, override_mmr_cap: false },
          }),
        `${label} added`,
        (userId) => (userId === user.pk ? label : rosterName(userId)),
      ),
    );
  };

  const saveName = async () => {
    const trimmed = name.trim();
    if (!trimmed) return setNameError('Team name is required');
    if (trimmed.length > TEAM_NAME_MAX)
      return setNameError(
        `Team name must be at most ${TEAM_NAME_MAX} characters`,
      );
    setNameError(null);
    setRenaming(false);
    change(
      `Rename to ${trimmed}?`,
      guarded(
        'Could not rename the team',
        () =>
          rename.mutateAsync({
            teamId: team.pk,
            body: { name: trimmed, captain_user_id: null },
          }),
        'Team renamed',
      ),
    );
  };

  return (
    <div className="flex flex-col gap-3" data-testid="season-roster-editor">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span
          className="text-sm text-muted-foreground"
          data-testid="season-roster-count"
        >
          {members.length} of {season.roster_min}-{season.roster_max} players
        </span>
        <SecondaryButton
          size="sm"
          type="button"
          onClick={() => {
            setName(team.name);
            setNameError(null);
            setRenaming(true);
          }}
          data-testid="season-team-rename"
        >
          Rename team
        </SecondaryButton>
      </div>
      <ul className="flex flex-col gap-2" data-testid="season-roster-edit-list">
        {members.map((member, index) => {
          const user = member.user;
          const isCaptain = !!user && user.pk === captainPk;
          const label = user ? DisplayName(user) : DELETED_USER;
          return (
            <li
              key={user?.pk ?? `deleted-${index}`}
              className="flex flex-col gap-2 sm:flex-row sm:items-center"
              data-testid={`season-roster-edit-${user?.pk ?? 'deleted'}`}
            >
              <span className="flex min-w-0 flex-1 items-center gap-2">
                <UserAvatar
                  user={user ?? undefined}
                  size="sm"
                  border={isCaptain ? 'captain' : 'none'}
                  fallbackName={user ? undefined : DELETED_USER}
                />
                <span className="min-w-0 truncate">{label}</span>
                {isCaptain && <RosterStatusBadge status="captain" />}
                <MemberMmr
                  member={member}
                  playerCap={team.player_mmr_cap}
                  testIdPrefix="season-roster-edit"
                />
              </span>
              {user && !isCaptain && (
                <span className="flex items-center gap-2">
                  <RoleSelect
                    value={member.role}
                    disabled={busy}
                    onChange={(role) =>
                      change(
                        `Make ${label} a ${role}?`,
                        guarded(
                          'Could not change the role',
                          () =>
                            changeRole.mutateAsync({
                              teamId: team.pk,
                              userId: user.pk,
                              role,
                            }),
                          `${label} is now a ${role}`,
                        ),
                      )
                    }
                    label={`Role for ${label}`}
                    testId={`season-roster-role-${user.pk}`}
                  />
                  <RemoveIconButton
                    label={`Remove ${label}`}
                    disabled={busy}
                    onClick={() =>
                      change(
                        `Remove ${label}?`,
                        guarded(
                          'Could not remove the member',
                          () =>
                            remove.mutateAsync({
                              teamId: team.pk,
                              userId: user.pk,
                            }),
                          `${label} removed`,
                        ),
                      )
                    }
                    data-testid={`season-roster-remove-${user.pk}`}
                  />
                </span>
              )}
            </li>
          );
        })}
      </ul>
      <MmrCapSummary team={team} testIdPrefix="season-roster-editor" />
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-sm font-medium">Add a member</span>
          <RoleSelect
            value={newRole}
            onChange={setNewRole}
            label="Role for the new member"
            testId="season-roster-new-role"
          />
        </div>
        <EligibleUserPicker
          seasonId={season.pk}
          enabled={canPickMembers(season.viewer)}
          onSelect={onAdd}
          excludePks={members.flatMap((m) => (m.user ? [m.user.pk] : []))}
          testIdPrefix="season-roster-picker"
        />
      </div>

      <ConfirmDialog
        open={pending !== null}
        onOpenChange={(open) => {
          if (!open) setPending(null);
        }}
        title={pending?.title ?? 'Change roster?'}
        description={REAPPROVAL_WARNING}
        confirmLabel="Continue"
        variant="warning"
        onConfirm={async () => {
          const run = pending?.run;
          setPending(null);
          await run?.();
        }}
        confirmTestId="season-roster-confirm"
        contentTestId="season-roster-confirm-dialog"
      />
      {renaming && (
        <FormDialog
          open
          onOpenChange={setRenaming}
          title="Rename team"
          submitLabel="Save"
          isSubmitting={rename.isPending}
          onSubmit={saveName}
          size="sm"
          data-testid="season-team-rename-dialog"
          submitTestId="season-team-rename-submit"
        >
          <div className="flex flex-col gap-2">
            <Label htmlFor="season-team-rename-name">Team name</Label>
            <Input
              id="season-team-rename-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              aria-invalid={!!nameError}
              data-testid="season-team-rename-name"
            />
            {nameError && (
              <p className="text-sm text-error" role="alert">
                {nameError}
              </p>
            )}
          </div>
        </FormDialog>
      )}
    </div>
  );
}
