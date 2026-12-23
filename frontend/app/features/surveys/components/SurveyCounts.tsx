import { Progress } from '~/components/ui/progress';

export interface SurveyCount {
  id?: string;
  label: string;
  count: number;
}

/** Labelled counts; with `total`, each row also gets a share bar. */
export function SurveyCountList({
  counts,
  total,
  testIdPrefix,
  emptyMessage = 'None yet.',
}: {
  counts: SurveyCount[];
  total?: number;
  testIdPrefix: string;
  emptyMessage?: string;
}) {
  if (counts.length === 0)
    return (
      <p
        className="text-sm text-muted-foreground"
        data-testid={`${testIdPrefix}-empty`}
      >
        {emptyMessage}
      </p>
    );
  return (
    <dl className="flex flex-col gap-2" data-testid={`${testIdPrefix}-list`}>
      {counts.map((c) => {
        const share = total ? Math.round((c.count / total) * 100) : null;
        return (
          <div
            key={c.id ?? c.label}
            className="flex flex-col gap-1"
            data-testid={`${testIdPrefix}-row-${c.id ?? c.label}`}
          >
            <div className="flex items-baseline justify-between gap-3 text-sm">
              <dt className="min-w-0 wrap-anywhere">{c.label}</dt>
              <dd className="shrink-0 tabular-nums">
                {c.count}
                {share !== null && (
                  <span className="ml-1 text-muted-foreground">({share}%)</span>
                )}
              </dd>
            </div>
            {share !== null && (
              <Progress value={share} aria-label={`${c.label}: ${share}%`} />
            )}
          </div>
        );
      })}
    </dl>
  );
}
