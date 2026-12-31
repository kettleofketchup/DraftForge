import { useState } from 'react';
import { toast } from 'sonner';
import { RosterStatusBadge } from '~/components/team/manage/RosterStatusBadge';
import { RemoveIconButton } from '~/components/ui/buttons';
import { FormDialog } from '~/components/ui/dialogs';
import { Input } from '~/components/ui/input';
import { Label } from '~/components/ui/label';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';
import { useUserStore } from '~/store/userStore';
import { toastSeasonError, useRegisterTeam } from '../mutations';
import { canPickMembers } from '../permissions';
import { useSeason } from '../queries';
import {
  TEAM_NAME_MAX,
  type EligibleUserOut,
  type MemberRef,
  type MemberRole,
  type SeasonTeamOut,
} from '../schemas';
import { EligibleUserPicker } from './EligibleUserPicker';
import { RoleSelect } from './RoleSelect';

interface Picked {
  user: EligibleUserOut;
  ref: MemberRef;
  role: MemberRole;
}

interface Props {
  seasonId: number;
  leagueId: number;
  onOpenChange: (open: boolean) => void;
  onRegistered?: (team: SeasonTeamOut) => void;
}

/** Captain-led registration. Mount only while open. */
export function RegisterTeamDialog({
  seasonId,
  leagueId,
  onOpenChange,
  onRegistered,
}: Props) {
  const me = useUserStore((s) => s.currentUser);
  const { data: season } = useSeason(seasonId);
  const register = useRegisterTeam({ pk: seasonId, league_id: leagueId });
  const [name, setName] = useState('');
  const [picked, setPicked] = useState<Picked[]>([]);
  const [error, setError] = useState<string | null>(null);

  const count = picked.length + 1;
  const canPick = season ? canPickMembers(season.viewer) : false;
  const excludePks = [me.pk ?? 0, ...picked.map((p) => p.user.pk)];

  const add = (user: EligibleUserOut, ref: MemberRef) => {
    if (excludePks.includes(user.pk)) return;
    setPicked((list) => [...list, { user, ref, role: 'player' }]);
  };

  const submit = async () => {
    const trimmed = name.trim();
    if (!trimmed) return setError('Team name is required');
    if (trimmed.length > TEAM_NAME_MAX)
      return setError(`Team name must be at most ${TEAM_NAME_MAX} characters`);
    setError(null);
    try {
      const team = await register.mutateAsync({
        name: trimmed,
        members: picked.map((p) => ({ ...p.ref, role: p.role })),
      });
      toast.success(`${team.name} registered; a league admin will review it.`);
      onOpenChange(false);
      onRegistered?.(team);
    } catch (err) {
      toastSeasonError(err, 'Could not register the team', (userId) => {
        const found = picked.find((p) => p.user.pk === userId)?.user;
        return found ? DisplayName(found) : null;
      });
    }
  };

  return (
    <FormDialog
      open
      onOpenChange={onOpenChange}
      title="Register team"
      description={season ? `Register a team for ${season.name}.` : undefined}
      submitLabel="Register"
      isSubmitting={register.isPending}
      onSubmit={submit}
      size="lg"
      data-testid="season-register-dialog"
      submitTestId="season-register-submit"
    >
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-2">
          <Label htmlFor="season-register-name">Team name</Label>
          <Input
            id="season-register-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            aria-invalid={!!error}
            data-testid="season-register-name"
          />
          {error && (
            <p className="text-sm text-error" role="alert">
              {error}
            </p>
          )}
        </div>

        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-medium">Roster</span>
            <span
              className="text-sm text-muted-foreground"
              data-testid="season-register-count"
            >
              {season
                ? `${count} of ${season.roster_min}-${season.roster_max}`
                : `${count}`}
            </span>
          </div>
          <ul
            className="flex flex-col gap-2"
            data-testid="season-register-roster"
          >
            <li
              className="flex min-w-0 items-center gap-2"
              data-testid="season-register-captain"
            >
              <UserAvatar user={me} size="sm" border="captain" />
              <span className="min-w-0 truncate">{DisplayName(me)}</span>
              <RosterStatusBadge status="captain" />
            </li>
            {picked.map((p) => (
              <li
                key={p.user.pk}
                className="flex flex-col gap-2 sm:flex-row sm:items-center"
                data-testid={`season-register-member-${p.user.pk}`}
              >
                <span className="flex min-w-0 flex-1 items-center gap-2">
                  <UserAvatar user={p.user} size="sm" />
                  <span className="min-w-0 truncate">
                    {DisplayName(p.user)}
                  </span>
                  {p.user.league_mmr !== null && (
                    <span className="ml-auto shrink-0 text-xs tabular-nums text-muted-foreground">
                      {p.user.league_mmr} MMR
                    </span>
                  )}
                </span>
                <span className="flex items-center gap-2">
                  <RoleSelect
                    value={p.role}
                    onChange={(role) =>
                      setPicked((list) =>
                        list.map((x) =>
                          x.user.pk === p.user.pk ? { ...x, role } : x,
                        ),
                      )
                    }
                    label={`Role for ${DisplayName(p.user)}`}
                    testId={`season-register-role-${p.user.pk}`}
                  />
                  <RemoveIconButton
                    label={`Remove ${DisplayName(p.user)}`}
                    onClick={() =>
                      setPicked((list) =>
                        list.filter((x) => x.user.pk !== p.user.pk),
                      )
                    }
                    data-testid={`season-register-remove-${p.user.pk}`}
                  />
                </span>
              </li>
            ))}
          </ul>
        </div>

        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium">Add members</span>
          <EligibleUserPicker
            seasonId={seasonId}
            enabled={canPick}
            onSelect={add}
            excludePks={excludePks}
            testIdPrefix="season-register-picker"
          />
        </div>
      </div>
    </FormDialog>
  );
}
