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
      className="flex flex-col gap-3"
      data-testid="survey-delivery-summary"
    >
      <h5 className="font-semibold">Delivery status</h5>
      <p className="text-sm text-muted-foreground">
        Retry is explicit after same-destination credential or enablement
        repair. It checks the current configuration version and never redirects
        a held response. Receiver storage may remain unavailable.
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
      <div className="flex gap-2">
        <SecondaryButton
          type="button"
          disabled={!cursor || deliveries.isFetching}
          onClick={() => setCursor(null)}
        >
          First export page
        </SecondaryButton>
        <SecondaryButton
          type="button"
          disabled={!deliveries.data?.next_cursor || deliveries.isFetching}
          onClick={() => setCursor(deliveries.data?.next_cursor ?? null)}
        >
          Next export page
        </SecondaryButton>
      </div>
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
    <div className="flex min-w-0 flex-col gap-2 rounded-md border p-3 text-sm">
      <p className="break-all font-mono text-xs">{delivery.delivery_id}</p>
      <p>{delivery.state}</p>
      {delivery.reason && (
        <p>
          {reasons[delivery.reason] ??
            'Delivery is held. Check the saved connection before retrying.'}
        </p>
      )}
      {!saved?.survey_export_available && (
        <p role="status">
          Survey export unavailable: durable receiver storage is not enabled.
        </p>
      )}
      <SecondaryButton
        type="button"
        className="max-w-full whitespace-normal"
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
      header: 'Export delivery and recovery',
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
      emptyMessage="No export deliveries on this page."
      data-testid="survey-deliveries-table"
    />
  );
}
