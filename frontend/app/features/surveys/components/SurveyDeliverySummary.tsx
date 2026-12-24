import { useMemo, useState } from 'react';
import { useOrganization } from '~/components/organization/hooks/useOrganization';
import { SecondaryButton } from '~/components/ui/buttons';
import { DataTable, type AppColumnDef } from '~/components/ui/data-table';
import { useConnection } from '~/features/api-tokens/connectionQueries';
import { useOrgFeatureAccess } from '~/features/org-features';
import type { SurveyAccess } from '../access';
import type { DeliveryRecord } from '../api.generated';
import {
  useResumeSurveyExport,
  useSurveyDeliveries,
} from '../managementQueries';
import { Pager } from './SurveyResults';
import { SurveyStateBadge } from './SurveyStateBadge';
const reasons: Record<string, string> = {
  survey_writeback_unavailable: 'Durable receiver storage is unavailable.',
  authority_lost: 'Connection authorization needs repair.',
  direction_disabled: 'Enable the saved connection and survey direction first.',
  destination_changed:
    'The destination changed. This delivery cannot be redirected.',
  configuration_changed: 'Configuration changed. Refresh before retrying.',
  auth_failed: 'Repair connection credentials before retrying.',
  credential_invalid: 'Repair connection credentials before retrying.',
  invalid_destination: 'Repair the original destination before retrying.',
  retries_exhausted: 'Automatic retries exhausted.',
  schema_rejected: 'Receiver rejected the response schema.',
  invalid_acknowledgement: 'Receiver did not acknowledge durable storage.',
};
export function SurveyDeliverySummary({
  surveyId,
  access,
}: {
  surveyId: string;
  access: SurveyAccess;
}) {
  const [cursor, setCursor] = useState<string | null>(null);
  const deliveries = useSurveyDeliveries(
    surveyId,
    access,
    access.canManage,
    cursor,
  );
  if (!access.canManage) return null;
  return (
    <section
      className="flex min-w-0 flex-col gap-4"
      data-testid="survey-delivery-summary"
    >
      <p className="text-sm text-muted-foreground">
        Held exports wait until the original connection is repaired. Retrying
        checks the connection's current settings and never sends a response
        somewhere else.
      </p>
      {deliveries.isError && (
        <p role="alert" className="text-sm text-destructive">
          Export status could not be loaded.
        </p>
      )}
      <SurveyDeliveryTable
        deliveries={deliveries.data?.deliveries ?? []}
        access={access}
        surveyId={surveyId}
      />
      <Pager
        cursor={cursor}
        next={deliveries.data?.next_cursor ?? null}
        busy={deliveries.isFetching}
        onChange={setCursor}
        labels={['First page', 'Next page']}
      />
    </section>
  );
}
function Recovery({
  delivery,
  access,
  surveyId,
}: {
  delivery: DeliveryRecord;
  access: SurveyAccess;
  surveyId: string;
}) {
  const { organization } = useOrganization(access.orgId);
  const features = useOrgFeatureAccess(organization ?? undefined);
  const connection = useConnection(
    access.orgId,
    features,
    delivery.connection_id,
  );
  const resume = useResumeSurveyExport(surveyId, access);
  const [message, setMessage] = useState('');
  const saved = connection.data;
  return (
    <div className="flex min-w-0 flex-col gap-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <SurveyStateBadge
          state={delivery.state}
          testId={`survey-delivery-state-${delivery.delivery_id}`}
        />
        <p className="min-w-0 break-all font-mono text-xs text-muted-foreground">
          {delivery.delivery_id}
        </p>
      </div>
      {delivery.reason && (
        <p>
          {reasons[delivery.reason] ??
            'Delivery is held. Check the saved connection before retrying.'}
        </p>
      )}
      {!saved?.survey_export_available &&
        delivery.reason !== 'survey_writeback_unavailable' && (
          <p role="status" className="text-muted-foreground">
            Survey export unavailable: durable receiver storage is not enabled.
          </p>
        )}
      <SecondaryButton
        type="button"
        className="max-w-full self-start whitespace-normal"
        disabled={
          !saved?.survey_export_available ||
          !saved.enabled ||
          !saved.survey_push_enabled ||
          resume.isPending ||
          !['held', 'paused', 'retry'].includes(delivery.state)
        }
        onClick={async () => {
          if (!saved) return;
          setMessage('');
          try {
            await resume.mutateAsync({
              delivery: delivery.delivery_id,
              body: { expected_config_version: saved.config_version },
            });
            setMessage('Retry queued; delivery is not yet confirmed.');
          } catch {
            setMessage(
              'Retry was not queued. Refresh the connection; its version, destination or authorization may have changed.',
            );
            await connection.refetch();
          }
        }}
      >
        Retry after connection repair
      </SecondaryButton>
      {message && <p role="status">{message}</p>}
    </div>
  );
}

export function makeSurveyDeliveryColumns(
  access: SurveyAccess,
  surveyId: string,
): AppColumnDef<DeliveryRecord>[] {
  return [
    {
      id: 'delivery',
      header: 'Export',
      enableSorting: false,
      cell: ({ row }) => (
        <Recovery delivery={row.original} access={access} surveyId={surveyId} />
      ),
    },
  ];
}
function SurveyDeliveryTable({
  deliveries,
  access,
  surveyId,
}: {
  deliveries: DeliveryRecord[];
  access: SurveyAccess;
  surveyId: string;
}) {
  const columns = useMemo(
    () => makeSurveyDeliveryColumns(access, surveyId),
    [access, surveyId],
  );
  return (
    <DataTable
      columns={columns}
      data={deliveries}
      getRowId={(d) => d.delivery_id}
      getRowTestId={(d) => `survey-deliveries-row-${d.delivery_id}`}
      pageSize={100}
      emptyMessage="No exports yet."
      data-testid="survey-deliveries-table"
    />
  );
}
