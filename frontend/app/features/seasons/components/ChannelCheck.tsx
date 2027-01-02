import {
  DiscordPermissionBadge,
  type PermissionQuery,
} from '~/features/discord-permissions';

interface Props {
  query: PermissionQuery;
  checkKey: string;
  label: string;
  'data-testid': string;
}

/** Whether the bot can post in the chosen channel. Never blocks saving. */
export function ChannelCheck({
  query,
  checkKey,
  label,
  'data-testid': testId,
}: Props) {
  const result = query.results.get(checkKey);
  return (
    <div
      className="flex flex-wrap items-center gap-2 text-sm"
      data-testid={testId}
    >
      <DiscordPermissionBadge
        operationLabel={label}
        result={result}
        state={query.state}
      />
      {result?.status === 'missing_permissions' && (
        <span className="text-warning">
          The bot may not be able to post here. You can still save.
        </span>
      )}
    </div>
  );
}
