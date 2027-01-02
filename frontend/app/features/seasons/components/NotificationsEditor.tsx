import { useId, useState } from 'react';
import { SecondaryButton } from '~/components/ui/buttons';
import { Label } from '~/components/ui/label';
import { Switch } from '~/components/ui/switch';
import { MESSAGE_REGISTRY } from '~/lib/notifications/messageTypes.generated';
import {
  messageFor,
  messageStatus,
  textProblem,
  visibleOptions,
} from '../notificationRules';
import type {
  MessageConfig,
  NotificationCatalogItem,
  NotificationConfig,
} from '../schemas';
import { MessageOptions } from './MessageOptions';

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
}: Props) {
  const id = useId();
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
}

function MessageRow({
  config,
  message,
  spec,
  onChange,
  readOnly,
  showMutable,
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
            {messageStatus(config, message, spec)}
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
      {open && customizable && (
        <div id={`${id}-options`}>
          <MessageOptions
            message={message}
            spec={spec}
            onChange={onChange}
            readOnly={readOnly}
          />
        </div>
      )}
    </div>
  );
}
