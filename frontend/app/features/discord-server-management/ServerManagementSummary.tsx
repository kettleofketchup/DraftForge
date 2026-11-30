import type { ReactNode, RefObject } from 'react';
import type { SettingsDialogHandle } from '~/components/patterns/SettingsDialog';
import type { SettingsFormUnit } from '~/components/patterns/settingsSaveBar';
import { Skeleton } from '~/components/ui/skeleton';
import { extractApiError } from '~/lib/apiError';
import { useServerManagement } from './queries';

const STATE_LABELS = {
  disabled: 'Off',
  enabled: 'On',
  revoking: 'Removing roles',
} as const;

function ServerManagementSummary({
  organizationId,
  enabled,
}: {
  organizationId: number;
  enabled: boolean;
}) {
  const config = useServerManagement(organizationId, enabled);
  if (config.isError)
    return (
      <p className="text-sm text-destructive" data-testid="org-dsm-error">
        {extractApiError(config.error) ??
          'Failed to load server management settings'}
      </p>
    );
  if (!config.data) return <Skeleton className="h-24 w-full" />;
  const { state, verified, admin_role, staff_role, categories, sync } =
    config.data;
  const rows: [string, string][] = [
    ['Server management', STATE_LABELS[state]],
    ['Server verified', verified ? 'Yes' : 'No'],
    ['DF Admin role', admin_role.id ? admin_role.name : 'Not set'],
    ['DF Staff role', staff_role.id ? staff_role.name : 'Not set'],
    ['Categories', String(categories.length)],
    ['Last sync', sync.state],
  ];
  return (
    <dl
      className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm"
      data-testid="org-dsm-summary"
    >
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-muted-foreground">{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function useServerManagementSection(
  organizationId: number,
  enabled: boolean,
  _sectionsRef: RefObject<SettingsDialogHandle<string> | null>,
): { content: ReactNode; unit?: SettingsFormUnit } {
  return {
    content: (
      <ServerManagementSummary
        organizationId={organizationId}
        enabled={enabled}
      />
    ),
  };
}
