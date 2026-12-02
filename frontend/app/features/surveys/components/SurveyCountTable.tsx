import { useMemo } from 'react';
import { DataTable, type AppColumnDef } from '~/components/ui/data-table';
export interface SurveyCount {
  id?: string;
  label: string;
  count: number;
}
export type SurveyCountColumnId = 'label' | 'count';
export const DEFAULT_SURVEY_COUNT_COLUMNS: readonly SurveyCountColumnId[] = [
  'label',
  'count',
];
export function makeSurveyCountColumns(): AppColumnDef<SurveyCount>[] {
  return [
    {
      id: 'label',
      accessorKey: 'label',
      header: 'Measure',
      enableSorting: false,
    },
    {
      id: 'count',
      accessorKey: 'count',
      header: 'Count',
      enableSorting: false,
      meta: {
        headClassName: 'w-24 text-right',
        cellClassName: 'w-24 text-right tabular-nums',
      },
    },
  ];
}
export function SurveyCountTable({
  counts,
  testIdPrefix,
}: {
  counts: SurveyCount[];
  testIdPrefix: string;
}) {
  const columns = useMemo(() => makeSurveyCountColumns(), []);
  return (
    <DataTable
      columns={columns}
      data={counts}
      getRowId={(r) => r.id ?? r.label}
      getRowTestId={(r) => `${testIdPrefix}-row-${r.id ?? r.label}`}
      pageSize={100}
      data-testid={`${testIdPrefix}-table`}
      emptyMessage="No counts yet."
    />
  );
}
