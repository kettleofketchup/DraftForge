import { useId } from 'react';
import type { DiscordChannel, DiscordRole } from '~/components/api/api';
import { DiscordChannelPicker } from '~/components/events/DiscordChannelPicker';
import { DiscordRolePicker } from '~/components/events/DiscordRolePicker';
import { Label } from '~/components/ui/label';
import { RadioGroup, RadioGroupItem } from '~/components/ui/radio-group';
import { Textarea } from '~/components/ui/textarea';
import { ToggleGroup, ToggleGroupItem } from '~/components/ui/toggle-group';
import {
  deliveryOf,
  leadChoices,
  leadLabel,
  LEADS_MAX,
  leadsOf,
  recipientsOf,
  textProblem,
  toggleLead,
  visibleOptions,
  type Delivery,
  type Recipients,
} from '../notificationRules';
import type { MessageConfig, NotificationCatalogItem } from '../schemas';

const TEXT_MAX = 500;

const RECIPIENT_CHOICES: { value: Recipients; label: string }[] = [
  { value: 'roster', label: 'Whole roster' },
  { value: 'captains', label: 'Captains only' },
];

const DELIVERY_CHOICES: { value: Delivery; label: string }[] = [
  { value: 'dm', label: 'DM' },
  { value: 'channel', label: 'Channel post' },
  { value: 'both', label: 'Both' },
];

/** What the channel and role pickers need. */
export interface DiscordTargets {
  linked: boolean;
  defaultChannelId: string | null;
  loadChannels: (refresh: boolean) => Promise<DiscordChannel[]>;
  loadRoles: (refresh: boolean) => Promise<DiscordRole[]>;
}

interface Props {
  message: MessageConfig;
  spec: NotificationCatalogItem;
  onChange: (message: MessageConfig) => void;
  readOnly?: boolean;
  discord: DiscordTargets;
}

/** One message's own settings, limited to the options it supports. */
export function MessageOptions({
  message,
  spec,
  onChange,
  readOnly = false,
  discord,
}: Props) {
  const id = useId();
  const options = visibleOptions(message, spec);
  const posts = options.includes('channel');
  const testId = `notification-${spec.key}`;
  const problem = textProblem(message.custom_text, spec.placeholders);
  return (
    <div className="flex flex-col gap-3">
      {options.includes('recipients') && (
        <Choice
          label="Send to"
          choices={RECIPIENT_CHOICES}
          value={recipientsOf(message)}
          onChange={(recipients) => onChange({ ...message, recipients })}
          disabled={readOnly}
          testId={`${testId}-recipients`}
        />
      )}
      {options.includes('delivery') && (
        <Choice
          label="Send as"
          choices={DELIVERY_CHOICES.map((choice) => ({
            ...choice,
            disabled: choice.value !== 'dm' && !discord.linked,
          }))}
          value={deliveryOf(message, spec)}
          onChange={(delivery) => onChange({ ...message, delivery })}
          disabled={readOnly}
          testId={`${testId}-delivery`}
        />
      )}
      {options.includes('lead_minutes') && (
        <LeadTimes message={message} onChange={onChange} readOnly={readOnly} />
      )}
      {posts && !discord.linked && (
        <p className="text-sm text-muted-foreground">
          A channel can be chosen once the organization has a Discord server.
        </p>
      )}
      {posts && discord.linked && (
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="flex min-w-0 flex-col gap-2">
            <Label htmlFor={`${id}-channel`}>Channel</Label>
            <DiscordChannelPicker
              id={`${id}-channel`}
              loader={discord.loadChannels}
              value={message.channel_id ?? ''}
              onChange={(channel) =>
                onChange({ ...message, channel_id: channel || null })
              }
              clearable={{
                label: 'Season default',
                fallbackChannelId: discord.defaultChannelId ?? undefined,
              }}
              disabled={readOnly}
              data-testid={`${testId}-channel`}
            />
          </div>
          {options.includes('role') && (
            <div className="flex min-w-0 flex-col gap-2">
              <Label id={`${id}-role-label`} htmlFor={`${id}-role`}>
                Ping role
              </Label>
              <DiscordRolePicker
                id={`${id}-role`}
                aria-labelledby={`${id}-role-label ${id}-role`}
                loader={discord.loadRoles}
                value={message.mention_role_id ? [message.mention_role_id] : []}
                onChange={([role]) =>
                  onChange({ ...message, mention_role_id: role ?? null })
                }
                placeholder="None"
                disabled={readOnly}
                single
                data-testid={`${testId}-role`}
              />
            </div>
          )}
        </div>
      )}
      {options.includes('text') && (
        <div className="flex flex-col gap-2">
          <Label htmlFor={`${id}-text`}>Your text</Label>
          <Textarea
            id={`${id}-text`}
            rows={2}
            maxLength={TEXT_MAX}
            placeholder="Leave blank for the standard text"
            value={message.custom_text}
            onChange={(e) =>
              onChange({ ...message, custom_text: e.target.value })
            }
            disabled={readOnly}
            aria-invalid={problem !== null}
            aria-describedby={
              problem ? `${id}-problem ${id}-hint` : `${id}-hint`
            }
            data-testid={`notification-${spec.key}-text`}
          />
          {problem && (
            <p id={`${id}-problem`} className="text-sm text-error" role="alert">
              {problem}
            </p>
          )}
          <div
            id={`${id}-hint`}
            className="flex flex-col gap-1 text-sm text-muted-foreground"
          >
            <p className="wrap-anywhere">
              Use: {spec.placeholders.map((name) => `{${name}}`).join(' ')}
            </p>
            {spec.placeholders.includes('round') && (
              <p>{'{round} reads like "Week 3" or "Semifinals".'}</p>
            )}
            <p>The details and a link are always added below your text.</p>
          </div>
        </div>
      )}
    </div>
  );
}

function Choice<T extends string>({
  label,
  choices,
  value,
  onChange,
  disabled,
  testId,
}: {
  label: string;
  choices: { value: T; label: string; disabled?: boolean }[];
  value: T;
  onChange: (value: T) => void;
  disabled: boolean;
  testId: string;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-2">
      <Label id={`${id}-label`}>{label}</Label>
      <RadioGroup
        aria-labelledby={`${id}-label`}
        className="flex flex-wrap gap-x-6 gap-y-2"
        value={value}
        onValueChange={(next) => onChange(next as T)}
        disabled={disabled}
      >
        {choices.map((choice) => (
          <div key={choice.value} className="flex items-center gap-2">
            <RadioGroupItem
              value={choice.value}
              id={`${id}-${choice.value}`}
              disabled={choice.disabled}
              data-testid={`${testId}-${choice.value}`}
            />
            <Label htmlFor={`${id}-${choice.value}`}>{choice.label}</Label>
          </div>
        ))}
      </RadioGroup>
    </div>
  );
}

function LeadTimes({
  message,
  onChange,
  readOnly,
}: Required<Pick<Props, 'message' | 'onChange' | 'readOnly'>>) {
  const id = useId();
  const leads = leadsOf(message);
  return (
    <div className="flex flex-col gap-2">
      <Label id={`${id}-leads`}>When</Label>
      <ToggleGroup
        type="multiple"
        variant="outline"
        className="flex-wrap"
        aria-labelledby={`${id}-leads`}
        aria-describedby={`${id}-leads-hint`}
        value={leads.map(String)}
      >
        {leadChoices(leads).map((minutes) => {
          const chosen = leads.includes(minutes);
          const locked = chosen
            ? leads.length === 1
            : leads.length >= LEADS_MAX;
          return (
            <ToggleGroupItem
              key={minutes}
              type="button"
              value={String(minutes)}
              className="flex-none px-3 data-[state=on]:disabled:opacity-100"
              onClick={() =>
                onChange({
                  ...message,
                  lead_minutes: toggleLead(leads, minutes),
                })
              }
              disabled={readOnly || locked}
              data-testid={`notification-${message.key}-lead-${minutes}`}
            >
              {leadLabel(minutes)}
            </ToggleGroupItem>
          );
        })}
      </ToggleGroup>
      <p id={`${id}-leads-hint`} className="text-sm text-muted-foreground">
        Before the match. Choose 1 to {LEADS_MAX}.
      </p>
    </div>
  );
}
