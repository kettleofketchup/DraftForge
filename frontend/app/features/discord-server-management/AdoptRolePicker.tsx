import { useQuery, useQueryClient } from '@tanstack/react-query';
import { RefreshCw } from 'lucide-react';
import { useState } from 'react';
import { getDiscordRoles } from '~/components/api/eventsAPI';
import { discordKeys } from '~/components/discord/queryKeys';
import { SecondaryButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs/ConfirmDialog';
import { Skeleton } from '~/components/ui/skeleton';
import { permissionLabel } from '~/features/discord-permissions/copy';
import { extractApiError } from '~/lib/apiError';
import { ConfirmRequiredError } from './api';
import {
  aboveBotText,
  adoptConfirmText,
  CLEAR_PERMISSIONS_TITLE,
  COPY,
  errorText,
  ROLE_LABELS,
  type RoleSlotKey,
} from './copy';
import { useSetDfRole } from './queries';
import type { ConfirmRequired } from './schemas';

const ROLES_STALE_MS = 5 * 60_000;

type Pending = {
  roleId: string;
  roleName: string;
  clear: boolean;
  confirm: ConfirmRequired | null;
};

function hasPermissions(permissions: string | undefined): boolean {
  return !!permissions && permissions !== '0';
}

export function AdoptRolePicker({
  orgId,
  which,
  excludeIds,
  botRoleName,
  onDone,
}: {
  orgId: number;
  which: RoleSlotKey;
  excludeIds: readonly string[];
  botRoleName: string | null;
  onDone: () => void;
}) {
  const qc = useQueryClient();
  const roles = useQuery({
    queryKey: discordKeys.roles(orgId),
    queryFn: () => getDiscordRoles(orgId),
    staleTime: ROLES_STALE_MS,
    retry: false,
  });
  const setRole = useSetDfRole(orgId);
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const adopt = async (next: Pending, confirm: boolean): Promise<void> => {
    setError(null);
    try {
      await setRole.mutateAsync({
        which,
        mode: 'adopt',
        role_id: next.roleId,
        clear_permissions: next.clear,
        confirm,
      });
      setPending(null);
      onDone();
    } catch (err) {
      if (err instanceof ConfirmRequiredError && !confirm) {
        setPending({ ...next, confirm: err.confirm });
        return;
      }
      setPending(null);
      setError(errorText(err, 'Could not use this role'));
    }
  };

  const refresh = async (): Promise<void> => {
    setRefreshing(true);
    try {
      await qc.fetchQuery({
        queryKey: discordKeys.roles(orgId),
        queryFn: () => getDiscordRoles(orgId, true),
        staleTime: 0,
      });
    } catch (err) {
      setError(extractApiError(err) ?? 'Could not refresh Discord roles');
    } finally {
      setRefreshing(false);
    }
  };

  const offered = (roles.data ?? [])
    .filter((r) => !excludeIds.includes(r.id))
    .sort((a, b) => b.position - a.position);
  const bits = pending?.confirm?.bits_to_clear ?? [];

  return (
    <div
      className="flex flex-col gap-2 rounded-md border border-border p-3"
      data-testid={`org-dsm-adopt-${which}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium">
          Pick a role for {ROLE_LABELS[which]}
        </span>
        <SecondaryButton
          type="button"
          size="sm"
          disabled={refreshing}
          onClick={() => void refresh()}
          data-testid={`org-dsm-adopt-refresh-${which}`}
        >
          <RefreshCw className="size-4" aria-hidden="true" />
          Refresh
        </SecondaryButton>
      </div>
      {roles.isPending && <Skeleton className="h-16 w-full" />}
      {roles.isError && (
        <p className="text-sm text-destructive">
          {extractApiError(roles.error) ?? 'Could not load Discord roles'}
        </p>
      )}
      {roles.data && offered.length === 0 && (
        <p className="text-sm text-muted-foreground">No roles to pick.</p>
      )}
      <ul className="flex flex-col gap-1">
        {offered.map((role) => {
          const above = role.above_bot === true;
          const perms = hasPermissions(role.permissions);
          return (
            <li
              key={role.id}
              className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="min-w-0 text-sm">
                <span className="font-medium">{role.name}</span>
                {perms && (
                  <span className="text-muted-foreground">
                    {' '}
                    · {COPY.hasServerPermissions}
                  </span>
                )}
                {above && (
                  <p
                    className="text-xs text-muted-foreground"
                    data-testid={`org-dsm-adopt-above-${role.id}`}
                  >
                    {aboveBotText(role.name, botRoleName)}
                  </p>
                )}
              </div>
              <SecondaryButton
                type="button"
                size="sm"
                disabled={above || setRole.isPending}
                data-testid={`org-dsm-adopt-role-${role.id}`}
                onClick={() =>
                  void adopt(
                    {
                      roleId: role.id,
                      roleName: role.name,
                      clear: perms,
                      confirm: null,
                    },
                    false,
                  )
                }
              >
                Use
              </SecondaryButton>
            </li>
          );
        })}
      </ul>
      {error && (
        <p
          className="text-sm text-destructive"
          data-testid={`org-dsm-adopt-error-${which}`}
        >
          {error}
        </p>
      )}
      <div>
        <SecondaryButton type="button" size="sm" onClick={onDone}>
          Cancel
        </SecondaryButton>
      </div>
      <ConfirmDialog
        open={pending?.confirm != null}
        onOpenChange={(open) => {
          if (!open) setPending(null);
        }}
        title={
          bits.length
            ? `${CLEAR_PERMISSIONS_TITLE}?`
            : `Use ${pending?.roleName ?? 'this role'} for ${ROLE_LABELS[which]}?`
        }
        description={adoptConfirmText(
          which,
          pending?.confirm?.existing_member_count ?? null,
        )}
        bodyContent={
          bits.length ? (
            <p className="text-sm" data-testid="org-dsm-adopt-clear-bits">
              DraftForge will clear these server-wide permissions from the role:{' '}
              {bits.map(permissionLabel).join(', ')}.
            </p>
          ) : undefined
        }
        variant="warning"
        confirmLabel={bits.length ? 'Adopt and clear' : 'Use role'}
        isLoading={setRole.isPending}
        confirmTestId="org-dsm-adopt-confirm"
        contentTestId="org-dsm-adopt-dialog"
        onConfirm={() => (pending ? adopt(pending, true) : undefined)}
      />
    </div>
  );
}
