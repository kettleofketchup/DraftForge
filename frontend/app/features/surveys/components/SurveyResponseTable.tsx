import { useMemo } from 'react';
import { DataTable, type AppColumnDef } from '~/components/ui/data-table';
import type { ResponseRecord } from '../api.generated';
export type SurveyResponseColumnId = 'response';
export const DEFAULT_SURVEY_RESPONSE_COLUMNS: readonly SurveyResponseColumnId[] =
  ['response'];
export function makeSurveyResponseColumns(): AppColumnDef<ResponseRecord>[] {
  return [
    {
      id: 'response',
      header: 'Response UUID and answers',
      enableSorting: false,
      cell: ({ row }) => {
        const r = row.original;
        return (
          <div className="min-w-0">
            <p className="wrap-anywhere font-mono text-xs">{r.response_id}</p>
            <dl className="mt-3 flex flex-col gap-2 text-sm">
              {r.questionnaire.questions.map((q) => {
                const value = r.answers[q.id];
                const label = (answer: string) =>
                  q.options?.find((o) => o.id === answer)?.label ?? answer;
                return (
                  <div key={q.id}>
                    <dt className="font-medium">{q.label}</dt>
                    <dd className="whitespace-pre-wrap wrap-anywhere">
                      {Array.isArray(value)
                        ? value.map(label).join(', ')
                        : typeof value === 'string'
                          ? label(value)
                          : (value ?? 'Not answered')}
                    </dd>
                  </div>
                );
              })}
            </dl>
          </div>
        );
      },
    },
  ];
}
export function SurveyResponseTable({
  responses,
  testIdPrefix = 'survey-responses',
}: {
  responses: ResponseRecord[];
  testIdPrefix?: string;
}) {
  const columns = useMemo(() => makeSurveyResponseColumns(), []);
  return (
    <DataTable
      columns={columns}
      data={responses}
      getRowId={(r) => r.response_id}
      getRowTestId={(r) => `${testIdPrefix}-row-${r.response_id}`}
      pageSize={100}
      emptyMessage="No responses for this revision on this page."
      data-testid={`${testIdPrefix}-table`}
    />
  );
}
