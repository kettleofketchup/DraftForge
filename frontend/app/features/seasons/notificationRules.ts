import type {
  MessageConfig,
  NotificationCatalogItem,
  NotificationConfig,
} from './schemas';

export type OptionKey = NotificationCatalogItem['options'][number];

export type Recipients = NonNullable<MessageConfig['recipients']>;

/** Who gets the message, or one text per choice of the `recipients` option. */
const RECIPIENTS: Record<
  MessageConfig['key'],
  string | Record<Recipients, string>
> = {
  'season.team_approved': 'DM to the captain',
  'season.team_rejected': 'DM to the captain',
  'season.result_review': 'DM to the other captain',
  'season.reschedule_proposed': 'DM to the other captain',
  'season.reschedule_declined': 'DM to the captain who proposed it',
  'season.match_time_changed': {
    roster: 'DM to both rosters',
    captains: 'DM to both captains',
  },
  'season.roster_added': 'DM to the player',
  'season.roster_removed': 'DM to the player',
  'season.match_reminder': {
    roster: 'DM to both rosters',
    captains: 'DM to both captains',
  },
};

/** The server fills in the default, so null only means "no choice yet". */
export function recipientsOf(message: MessageConfig): Recipients {
  return message.recipients ?? 'roster';
}

export const LEAD_PRESETS = [1440, 180, 60, 15];
export const LEADS_MAX = 3;

export function leadsOf(message: MessageConfig): number[] {
  return message.lead_minutes ?? [1440];
}

const longestFirst = (leads: Iterable<number>) =>
  [...leads].sort((a, b) => b - a);

/** The presets, plus any stored time that is not one of them. */
export function leadChoices(leads: readonly number[]): number[] {
  return longestFirst(new Set([...LEAD_PRESETS, ...leads]));
}

export function toggleLead(leads: readonly number[], lead: number): number[] {
  return leads.includes(lead)
    ? leads.filter((minutes) => minutes !== lead)
    : longestFirst([...leads, lead]);
}

/** "24 hours", "1 hour 30 minutes", "2 days" */
export function leadLabel(minutes: number): string {
  const days = minutes > 1440 ? Math.floor(minutes / 1440) : 0;
  const rest = minutes - days * 1440;
  const parts: [number, string][] = [
    [days, 'day'],
    [Math.floor(rest / 60), 'hour'],
    [rest % 60, 'minute'],
  ];
  return parts
    .filter(([count]) => count > 0)
    .map(([count, unit]) => `${count} ${unit}${count === 1 ? '' : 's'}`)
    .join(' ');
}

const LIST = new Intl.ListFormat('en-GB', { type: 'conjunction' });

/** What the message does now, e.g. "DM to the captain" or "Off". */
export function messageStatus(
  config: NotificationConfig,
  message: MessageConfig,
  spec: NotificationCatalogItem,
): string {
  if (!config.enabled || !message.enabled) return 'Off';
  const choices = RECIPIENTS[spec.key];
  const text =
    typeof choices === 'string' ? choices : choices[recipientsOf(message)];
  return spec.options.includes('lead_minutes')
    ? `${text}, ${LIST.format(leadsOf(message).map(leadLabel))} before`
    : text;
}

/** The options that take effect with the message's current settings. */
export function visibleOptions(
  _message: MessageConfig,
  spec: NotificationCatalogItem,
): OptionKey[] {
  return spec.options;
}

/** Mirrors `PLACEHOLDER_RE` in backend seasons/notices/config.py. */
const PLACEHOLDER_RE = /\{([^{}]*)\}/g;

export function unknownPlaceholders(
  text: string,
  allowed: readonly string[],
): string[] {
  const names = [...text.matchAll(PLACEHOLDER_RE)].map(([, name]) => name);
  return [...new Set(names)].filter((name) => !allowed.includes(name));
}

/** Why the server would refuse the text, or null. */
export function textProblem(
  text: string,
  allowed: readonly string[],
): string | null {
  const unknown = unknownPlaceholders(text, allowed);
  if (unknown.length > 0)
    return `${unknown.map((name) => `{${name}}`).join(', ')} cannot be used in this message.`;
  return /[{}]/.test(text.replace(PLACEHOLDER_RE, ''))
    ? 'Curly braces can only be used around a placeholder.'
    : null;
}

export function messageFor(
  config: NotificationConfig,
  key: MessageConfig['key'],
): MessageConfig | undefined {
  return config.messages?.find((message) => message.key === key);
}

export function configHasProblems(
  config: NotificationConfig,
  catalog: readonly NotificationCatalogItem[],
): boolean {
  return catalog.some(
    (spec) =>
      textProblem(
        messageFor(config, spec.key)?.custom_text ?? '',
        spec.placeholders,
      ) !== null,
  );
}

export function messagesOffCount(config: NotificationConfig): number {
  return (config.messages ?? []).filter((message) => !message.enabled).length;
}

/** "on, 2 types off", "on" or "off" */
export function messagesSummary(config: NotificationConfig): string {
  if (!config.enabled) return 'off';
  const off = messagesOffCount(config);
  return off === 0 ? 'on' : `on, ${off} ${off === 1 ? 'type' : 'types'} off`;
}
