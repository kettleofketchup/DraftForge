import { TriangleAlert } from 'lucide-react';
import { Alert, AlertDescription, AlertTitle } from '~/components/ui/alert';
import { formatDateTime } from '../format';
import type { NoticeProblem, NotificationCatalogItem } from '../schemas';

const REASONS: Record<NoticeProblem['reason'], string> = {
  failed:
    'was not posted. Check that the channel still exists and the bot can post there.',
  uncertain:
    'may not have been posted, because Discord did not confirm it. Check the channel.',
};

interface Props {
  problems: NoticeProblem[];
  catalog: NotificationCatalogItem[];
}

export function NoticeProblems({ problems, catalog }: Props) {
  if (problems.length === 0) return null;
  return (
    <Alert
      role="note"
      data-testid="notifications-problems"
      className="border-warning/30 bg-warning/10 [&>svg]:text-warning"
    >
      <TriangleAlert aria-hidden="true" />
      <AlertTitle>Recent problems</AlertTitle>
      <AlertDescription>
        <ul className="flex flex-col gap-1">
          {problems.map((problem, index) => (
            <li key={index}>
              {catalog.find((spec) => spec.key === problem.message_key)
                ?.label ?? 'A message'}{' '}
              ({formatDateTime(problem.at)}) {REASONS[problem.reason]}
            </li>
          ))}
        </ul>
      </AlertDescription>
    </Alert>
  );
}
