import { useId, useState } from 'react';
import { DiscordChannelPicker } from '~/components/events/DiscordChannelPicker';
import { SecondaryButton } from '~/components/ui/buttons';
import { Label } from '~/components/ui/label';
import { Switch } from '~/components/ui/switch';
import {
  RecheckPermissionsButton,
  usePermissionPreview,
  type PermissionQuery,
} from '~/features/discord-permissions';
import { MESSAGE_REGISTRY } from '~/lib/notifications/messageTypes.generated';
import {
  checkKey,
  clearSavedTargets,
  DEFAULT_CHECK,
  hasSavedTargets,
  messageFor,
  messageStatus,
  permissionChecks,
  textProblem,
  visibleOptions,
} from '../notificationRules';
import { useDiscordLoaders } from '../queries';
import type {
  MessageConfig,
  NoticeProblem,
  NotificationCatalogItem,
  NotificationConfig,
} from '../schemas';
import { ChannelCheck } from './ChannelCheck';
import { MessageOptions, type DiscordTargets } from './MessageOptions';
import { NoticeProblems } from './NoticeProblems';

export interface NotificationsScope {
  leagueId: number;
  kind: 'season' | 'template';
}

interface Props {
  value: NotificationConfig;
  onChange: (value: NotificationConfig) => void;
  catalog: NotificationCatalogItem[];
  readOnly?: boolean;
  scope: NotificationsScope;
  /** The league's organization has a Discord server. */
  discordLinked: boolean;
  problems?: NoticeProblem[];
}

const ENABLED_LABELS: Record<NotificationsScope['kind'], string> = {
  season: 'Send Discord messages for this season',
  template: 'Send Discord messages in seasons created from this template',
};

/** Which Discord messages a season or template sends. Renders no form of its own. */
export function NotificationsEditor({
  value,
  onChange,
  catalog,
  readOnly = false,
  scope,
  discordLinked,
  problems = [],
}: Props) {
  const id = useId();
  const loaders = useDiscordLoaders(scope.leagueId);
  const checks = permissionChecks(value, catalog);
  const permissions = usePermissionPreview({
    scope: { kind: 'league-season', leagueId: scope.leagueId, guildId: null },
    descriptors: checks,
    enabled: discordLinked && !readOnly,
  });
  const checked = new Set(
    discordLinked && !readOnly ? checks.map((check) => check.key) : [],
  );
  const canPost = catalog.some((spec) => spec.options.includes('channel'));
  const discord: DiscordTargets = {
    linked: discordLinked,
    defaultChannelId: value.channel_id,
    ...loaders,
  };
  const changeMessage = (next: MessageConfig) =>
    onChange({
      ...value,
      messages: value.messages?.map((m) => (m.key === next.key ? next : m)),
    });
  const groups = MESSAGE_REGISTRY.groups
    .map((group) => ({
      key: group.key,
      label: group.label,
      items: catalog.filter((spec) => spec.group === group.key),
    }))
    .filter((group) => group.items.length > 0);

  return (
    <div className="flex flex-col gap-4">
      <NoticeProblems problems={problems} catalog={catalog} />
      <div className="flex items-center justify-between gap-4">
        <Label htmlFor={`${id}-enabled`}>{ENABLED_LABELS[scope.kind]}</Label>
        <Switch
          id={`${id}-enabled`}
          type="button"
          checked={value.enabled}
          onCheckedChange={(enabled) => onChange({ ...value, enabled })}
          disabled={readOnly}
          data-testid="notifications-enabled"
        />
      </div>
      {canPost && !discordLinked && (
        <div className="flex flex-col items-start gap-2">
          <p
            className="text-sm text-muted-foreground"
            data-testid="notifications-unlinked"
          >
            This league&apos;s organization has no Discord server, so nothing
            can be posted to a channel. DMs still work.
          </p>
          {!readOnly && hasSavedTargets(value) && (
            <SecondaryButton
              size="sm"
              type="button"
              onClick={() => onChange(clearSavedTargets(value))}
              data-testid="notifications-clear-saved"
            >
              Clear saved channels and roles
            </SecondaryButton>
          )}
        </div>
      )}
      {canPost && discordLinked && (
        <div className="flex flex-col gap-2">
          <Label htmlFor={`${id}-channel`}>Default channel</Label>
          <DiscordChannelPicker
            id={`${id}-channel`}
            loader={loaders.loadChannels}
            value={value.channel_id ?? ''}
            onChange={(channel) =>
              onChange({ ...value, channel_id: channel || null })
            }
            clearable={{ label: 'No channel' }}
            disabled={readOnly}
            data-testid="notifications-channel"
          />
          {checked.size > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              {checked.has(DEFAULT_CHECK) && (
                <ChannelCheck
                  query={permissions}
                  checkKey={DEFAULT_CHECK}
                  label="Default channel"
                  data-testid="notifications-channel-check"
                />
              )}
              <RecheckPermissionsButton
                onRecheck={permissions.recheck}
                isRechecking={permissions.isRechecking}
                data-testid="notifications-recheck"
              />
            </div>
          )}
        </div>
      )}
      {groups.map((group) => {
        const allMutable = group.items.every((spec) => spec.mutable);
        return (
          <div
            key={group.key}
            role="group"
            aria-labelledby={`${id}-${group.key}`}
            className="flex flex-col gap-2"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <p
                id={`${id}-${group.key}`}
                className="text-sm font-semibold text-muted-foreground"
              >
                {group.label}
              </p>
              {allMutable && (
                <p className="text-sm text-muted-foreground">
                  Members can mute these
                </p>
              )}
            </div>
            {group.items.map((spec) => {
              const message = messageFor(value, spec.key);
              return (
                message && (
                  <MessageRow
                    key={spec.key}
                    config={value}
                    message={message}
                    spec={spec}
                    onChange={changeMessage}
                    readOnly={readOnly}
                    showMutable={spec.mutable && !allMutable}
                    discord={discord}
                    permissions={
                      checked.has(checkKey(spec.key)) ? permissions : null
                    }
                  />
                )
              );
            })}
          </div>
        );
      })}
    </div>
  );
}

interface RowProps {
  config: NotificationConfig;
  message: MessageConfig;
  spec: NotificationCatalogItem;
  onChange: (message: MessageConfig) => void;
  readOnly: boolean;
  showMutable: boolean;
  discord: DiscordTargets;
  /** Null when this message has no channel check of its own. */
  permissions: PermissionQuery | null;
}

function MessageRow({
  config,
  message,
  spec,
  onChange,
  readOnly,
  showMutable,
  discord,
  permissions,
}: RowProps) {
  const id = useId();
  const blocked = textProblem(message.custom_text, spec.placeholders) !== null;
  // Text that blocks saving must stay in view.
  const [open, setOpen] = useState(blocked);
  const testId = `notification-${spec.key}`;
  const customizable = visibleOptions(message, spec).length > 0;
  return (
    <div
      className="flex flex-col gap-3 rounded-md border border-border p-3"
      data-testid={`${testId}-row`}
    >
      <div className="flex items-center gap-3">
        <Switch
          id={`${id}-enabled`}
          type="button"
          checked={message.enabled}
          onCheckedChange={(enabled) => onChange({ ...message, enabled })}
          disabled={readOnly || !config.enabled}
          data-testid={`${testId}-enabled`}
        />
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <Label htmlFor={`${id}-enabled`}>{spec.label}</Label>
          <span
            className="text-sm text-muted-foreground"
            data-testid={`${testId}-status`}
          >
            {messageStatus(config, message, spec, discord.linked)}
          </span>
          {showMutable && (
            <span className="text-sm text-muted-foreground">
              Members can mute this
            </span>
          )}
        </div>
        {customizable && (
          <SecondaryButton
            size="sm"
            type="button"
            aria-label={`Customize ${spec.label}`}
            aria-expanded={open}
            aria-controls={open ? `${id}-options` : undefined}
            onClick={() => setOpen(blocked || !open)}
            data-testid={`${testId}-customize`}
          >
            Customize
          </SecondaryButton>
        )}
      </div>
      {permissions && (
        <ChannelCheck
          query={permissions}
          checkKey={checkKey(spec.key)}
          label={spec.label}
          data-testid={`${testId}-check`}
        />
      )}
      {open && customizable && (
        <div id={`${id}-options`}>
          <MessageOptions
            message={message}
            spec={spec}
            onChange={onChange}
            readOnly={readOnly}
            discord={discord}
          />
        </div>
      )}
    </div>
  );
}
