import { useEffect, useId, useState } from 'react';
import { toast } from 'sonner';
import { SecondaryButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { Switch } from '~/components/ui/switch';
import { extractApiError } from '~/lib/apiError';
import {
  useMembershipSyncStatus,
  useReconcileMembershipSync,
  useSetMembershipSync,
} from './queries';

interface Props {
  orgId: number;
  savedGuildId: string | null | undefined;
  guildDirty: boolean;
}
const paused =
  "Sync paused: Discord member access is unavailable. No members are being removed. We'll retry.";
export function DiscordMembershipSyncPanel({
  orgId,
  savedGuildId,
  guildDirty,
}: Props) {
  const id = useId();
  const status = useMembershipSyncStatus(orgId, { enabled: true });
  const setSync = useSetMembershipSync(orgId);
  const reconcile = useReconcileMembershipSync(orgId);
  const [confirmation, setConfirmation] = useState<{
    enabled: boolean;
    generation: number;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const data = status.data;
  const manualAvailableAt = data?.manual_reconcile_available_at
    ? Date.parse(data.manual_reconcile_available_at)
    : 0;
  useEffect(() => {
    if (manualAvailableAt <= Date.now()) return;
    const timer = window.setTimeout(
      () => setNow(Date.now()),
      Math.min(manualAvailableAt - Date.now(), 2147483647),
    );
    return () => window.clearTimeout(timer);
  }, [manualAvailableAt]);
  const busy = status.isPending || setSync.isPending || reconcile.isPending;
  const blocked = !savedGuildId || guildDirty;
  const explain = guildDirty
    ? 'Save the linked server first.'
    : !savedGuildId
      ? 'Connect a Discord server first.'
      : null;
  const report = (err: unknown) => {
    const message =
      extractApiError(err) ??
      'Could not update membership sync. Please try again.';
    setError(message);
    toast.error(message);
  };
  const stateCopy = !data
    ? 'Loading membership sync…'
    : data.state === 'pending' || data.state === 'syncing'
      ? 'Syncing members…'
      : data.state === 'queued'
        ? 'Repair queued. It starts when the bot picks it up.'
        : data.state === 'degraded' || data.state === 'blocked'
          ? paused
          : data.state === 'healthy'
            ? `Healthy${data.last_success_at ? ` — checked ${new Date(data.last_success_at).toLocaleString()}` : ''}`
            : 'Live membership sync is off.';
  const incomplete =
    data?.reason === 'repair_incomplete' || (data?.summary.failed ?? 0) > 0;

  return (
    <div
      className="flex flex-col gap-3 rounded-md border border-border p-4"
      data-testid="membership-sync-panel"
    >
      <div className="flex items-center justify-between gap-4">
        <label id={`${id}-label`} htmlFor={id} className="font-medium">
          Live membership sync
        </label>
        <Switch
          id={id}
          type="button"
          aria-labelledby={`${id}-label`}
          data-testid="membership-sync-toggle"
          checked={data?.enabled ?? false}
          disabled={busy || !data || (!data.enabled && blocked)}
          onCheckedChange={(enabled) => {
            if (!data) return;
            setError(null);
            setConfirmation({ enabled, generation: data.generation });
          }}
        />
      </div>
      <div className="flex flex-col gap-1 text-sm text-muted-foreground">
        <p>Add people who join this server and remove people who leave.</p>
        <p>Organization owners and admins are never removed.</p>
        <p>Profiles without a linked Discord account are unchanged.</p>
      </div>
      {explain && <p className="text-sm text-muted-foreground">{explain}</p>}
      <p
        aria-live="polite"
        role="status"
        data-testid="membership-sync-status"
        className="text-sm"
      >
        {stateCopy}
      </p>
      {(error || status.error) && (
        <p role="alert" className="text-sm text-destructive">
          {error ??
            extractApiError(status.error) ??
            'Could not load membership sync. Please try again.'}
        </p>
      )}
      {data?.enabled && data.last_attempt_at && (
        <p
          data-testid="membership-sync-summary"
          className="text-sm text-muted-foreground"
        >
          {incomplete ? 'Last repair incomplete: ' : 'Last repair: '}
          {data.summary.added} added · {data.summary.reactivated} rejoined ·{' '}
          {data.summary.deactivated} removed · {data.summary.protected}{' '}
          protected
        </p>
      )}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <SecondaryButton
          type="button"
          data-testid="membership-sync-reconcile"
          disabled={
            busy ||
            blocked ||
            !data?.enabled ||
            data.state === 'pending' ||
            data.state === 'queued' ||
            data.state === 'syncing' ||
            manualAvailableAt > now
          }
          onClick={() => {
            if (!data) return;
            setError(null);
            reconcile.mutate(
              { expected_generation: data.generation },
              { onError: report },
            );
          }}
        >
          {reconcile.isPending ? 'Queueing repair…' : 'Reconcile now'}
        </SecondaryButton>
        {manualAvailableAt > now && (
          <span className="text-xs text-muted-foreground">
            Available after {new Date(manualAvailableAt).toLocaleTimeString()}
          </span>
        )}
      </div>
      <div className="flex flex-col gap-1 text-sm text-muted-foreground">
        <p>Departures preserve MMR, teams and event history.</p>
        <p>
          Staff/promoter roles are revoked. League/operator assignments are
          inactive while the person is not a member.
        </p>
      </div>
      <ConfirmDialog
        open={confirmation !== null}
        onOpenChange={(open) => {
          if (!open) setConfirmation(null);
        }}
        title={
          confirmation?.enabled
            ? 'Enable live membership sync?'
            : 'Disable live membership sync?'
        }
        variant="warning"
        description={
          confirmation?.enabled ? (
            <>
              <p>
                Import all human members from the linked Discord server.
                Existing Discord-linked members absent from this server will be
                removed from the organization.
              </p>
              <p>Organization owners and admins are never removed.</p>
              <p>Profiles without a linked Discord account are unchanged.</p>
              <p>
                Staff/promoter roles are revoked. League/operator assignments
                are inactive while the person is not a member.
              </p>
            </>
          ) : (
            'Stops future changes. Existing departures and role revocations are not undone. Manual member management resumes.'
          )
        }
        confirmLabel={confirmation?.enabled ? 'Enable sync' : 'Disable sync'}
        confirmTestId="membership-sync-confirm"
        cancelTestId="membership-sync-cancel"
        isLoading={setSync.isPending}
        confirmDisabled={
          !confirmation ||
          (confirmation.enabled && blocked) ||
          data?.generation !== confirmation.generation
        }
        onConfirm={async () => {
          if (!confirmation) return;
          try {
            await setSync.mutateAsync({
              enabled: confirmation.enabled,
              expected_generation: confirmation.generation,
            });
          } catch (err) {
            report(err);
          }
        }}
      />
    </div>
  );
}
