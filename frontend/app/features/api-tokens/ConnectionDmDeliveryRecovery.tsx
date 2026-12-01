import { useMemo, useState } from 'react';
import { toast } from 'sonner';
import { Badge } from '~/components/ui/badge';
import { SecondaryButton } from '~/components/ui/buttons';
import { DataTable, type AppColumnDef } from '~/components/ui/data-table';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { Skeleton } from '~/components/ui/skeleton';
import { UserAvatar } from '~/components/user/UserAvatar';
import { DisplayName } from '~/components/user/avatar';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import { DM_KIND_LABELS } from './ConnectionDmDeliveryTab';
import type { ConnectionRecoveryPanelProps } from './ConnectionRecoveryPanel';
import {
  useConnectionDmDeliveries,
  useResumeDmDeliveries,
} from './connectionQueries';
import {
  connectionErrorCode,
  connectionErrorMessage,
  type DmDeliveryRow,
} from './connectionSchemas';

const log = getLogger('ConnectionDmDeliveryRecovery');

function makeDmDeliveryColumns(): AppColumnDef<DmDeliveryRow>[] {
  return [
    {
      id: 'member',
      header: 'Member and outcome',
      enableSorting: false,
      cell: ({ row: { original: row } }) => {
        const user = {
          nickname: row.display_name,
        };
        return (
          <div className="flex flex-col gap-1">
            <div className="flex items-center gap-2">
              <UserAvatar
                fallbackName={
                  row.display_name ? DisplayName(user) : 'Former member'
                }
                size="sm"
              />
              <span>
                {row.display_name ? DisplayName(user) : 'Former member'}
              </span>
            </div>
            <span className="text-xs text-muted-foreground">
              {DM_KIND_LABELS[row.kind]} · DM {row.dm_status} · Ledger{' '}
              {row.ledger_id}
            </span>
            <span className="text-xs text-muted-foreground">
              {row.attempts} attempts
              {row.last_reason
                ? ` · ${connectionErrorMessage(row.last_reason)}`
                : ''}
            </span>
          </div>
        );
      },
    },
    {
      id: 'state',
      header: 'Delivery',
      enableSorting: false,
      meta: { headClassName: 'w-28', cellClassName: 'w-28' },
      cell: ({ row }) => (
        <Badge variant="secondary">{row.original.state}</Badge>
      ),
    },
  ];
}

function DmDeliveryTable({ rows }: { rows: DmDeliveryRow[] }) {
  const columns = useMemo(() => makeDmDeliveryColumns(), []);
  return (
    <DataTable
      columns={columns}
      data={rows}
      getRowId={(row) => row.delivery_id}
      getRowTestId={(row) => `api-connection-dm-row-${row.delivery_id}`}
      emptyMessage="No DM deliveries yet"
      data-testid="api-connection-dm-table"
    />
  );
}

export function ConnectionDmDeliveryRecovery({
  orgId,
  access,
  connection,
  readOnly,
}: ConnectionRecoveryPanelProps) {
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const deliveries = useConnectionDmDeliveries(
    orgId,
    access,
    connection.id,
    null,
    true,
    cursors[cursors.length - 1],
  );
  const resume = useResumeDmDeliveries(orgId, access, connection.id);
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState('');
  const counts = deliveries.data?.counts;
  const reasons = deliveries.data?.paused_reasons ?? {};
  const locked = readOnly || Boolean(connection.archived_at);
  const act = async (rebind: boolean): Promise<void> => {
    setError(null);
    try {
      const { resumed } = await resume.mutateAsync({
        config_version: connection.config_version,
        ...(rebind ? { rebind_origin: true } : {}),
      });
      const message = `${resumed} paused DM deliveries will be retried`;
      setStatus(message);
      toast.success(message);
      setConfirm(false);
    } catch (err) {
      const code = connectionErrorCode(err);
      log.error('DM delivery recovery failed', {
        orgId,
        connectionId: connection.id,
        rebind,
        code,
      });
      setError(
        code
          ? connectionErrorMessage(code)
          : (extractApiError(err) ?? 'The action failed'),
      );
    }
  };
  return (
    <section
      className="flex flex-col gap-3 border-t border-border pt-4"
      aria-labelledby="api-connection-dm-recovery-heading"
      data-testid="api-connection-dm-recovery"
    >
      <h3
        id="api-connection-dm-recovery-heading"
        className="text-base font-semibold"
      >
        DM delivery
      </h3>
      <p className="sr-only" aria-live="polite">
        {status}
      </p>
      {error && (
        <p
          role="alert"
          className="text-sm text-destructive"
          data-testid="api-connection-dm-recovery-error"
        >
          {error}
        </p>
      )}
      {deliveries.isLoading ? (
        <Skeleton className="h-12 w-full" />
      ) : deliveries.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {extractApiError(deliveries.error) ?? 'Failed to load DM deliveries'}
        </p>
      ) : counts ? (
        <>
          <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
            {(['pending', 'in_flight', 'retry', 'paused'] as const).map(
              (state) => (
                <div key={state}>
                  <dt className="text-xs text-muted-foreground">{state}</dt>
                  <dd data-testid={`api-connection-dm-count-${state}`}>
                    {counts[state] ?? 0}
                  </dd>
                </div>
              ),
            )}
          </dl>
          <ul className="flex flex-col gap-1 text-xs">
            {Object.entries(reasons).map(([reason, n]) => (
              <li key={reason}>
                {n} paused: {connectionErrorMessage(reason)}
              </li>
            ))}
          </ul>
          {(counts.paused ?? 0) > 0 && (
            <p className="text-xs text-muted-foreground">
              Fix the cause and save before resuming. Resume does not change the
              destination for historical events. Recovery processes up to 500
              paused deliveries at a time.
            </p>
          )}
          {!locked && (
            <div className="flex flex-wrap gap-2">
              <SecondaryButton
                type="button"
                size="sm"
                className="min-h-11 sm:min-h-8"
                disabled={!counts.paused || resume.isPending}
                onClick={() => void act(false)}
                data-testid="api-connection-dm-resume"
              >
                Resume paused
              </SecondaryButton>
              {(reasons.origin_changed ?? 0) > 0 && (
                <SecondaryButton
                  type="button"
                  size="sm"
                  className="min-h-11 sm:min-h-8"
                  disabled={resume.isPending}
                  onClick={() => setConfirm(true)}
                  data-testid="api-connection-dm-rebind"
                >
                  Send to new destination
                </SecondaryButton>
              )}
            </div>
          )}
          <DmDeliveryTable rows={deliveries.data?.rows ?? []} />
          <p className="text-xs text-muted-foreground">
            Outstanding DM deliveries, oldest first. Counts include all
            deliveries.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <SecondaryButton
              type="button"
              size="sm"
              className="min-h-11 sm:min-h-8"
              disabled={cursors.length === 1 || deliveries.isFetching}
              onClick={() => setCursors((pages) => pages.slice(0, -1))}
              data-testid="api-connection-dm-previous"
            >
              Previous
            </SecondaryButton>
            <span className="text-xs text-muted-foreground" aria-live="polite">
              Page {cursors.length}
            </span>
            <SecondaryButton
              type="button"
              size="sm"
              className="min-h-11 sm:min-h-8"
              disabled={!deliveries.data?.next_cursor || deliveries.isFetching}
              onClick={() => {
                const next = deliveries.data?.next_cursor;
                if (next) setCursors((pages) => [...pages, next]);
              }}
              data-testid="api-connection-dm-next"
            >
              Next
            </SecondaryButton>
          </div>
        </>
      ) : null}
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title="Send historical DM events to the new destination?"
        description={`This allows paused origin-changed DM events to be sent to ${connection.outbound_base_url || 'the current destination'}. Their original payload and delivery ID are preserved. Only eligible events are retried, up to 500 at a time.`}
        confirmLabel="Send to new destination"
        variant="warning"
        isLoading={resume.isPending}
        onConfirm={() => act(true)}
        confirmTestId="api-connection-dm-rebind-confirm"
        cancelTestId="api-connection-dm-rebind-cancel"
      />
    </section>
  );
}
