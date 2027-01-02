import type { CheckDescriptor } from '~/features/discord-permissions';
import type {
  MessageConfig,
  NotificationCatalogItem,
  NotificationConfig,
} from './schemas';

export type OptionKey = NotificationCatalogItem['options'][number];

export type Recipients = NonNullable<MessageConfig['recipients']>;

const POST = 'Channel post';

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
  'season.registration_open': POST,
  'season.round_posted': POST,
  'season.results_posted': POST,
  'season.bracket_posted': POST,
  'season.champion_posted': POST,
};

/** The server fills in the default, so null only means "no choice yet". */
export function recipientsOf(message: MessageConfig): Recipients {
  return message.recipients ?? 'roster';
}

export type Delivery = NonNullable<MessageConfig['delivery']>;

/** A type with a channel but no choice of delivery only posts. */
export function deliveryOf(
  message: MessageConfig,
  spec: NotificationCatalogItem,
): Delivery {
  if (spec.options.includes('delivery')) return message.delivery ?? 'dm';
  return spec.options.includes('channel') ? 'channel' : 'dm';
}

/** The message's own channel, or the season's. */
export function channelOf(
  config: NotificationConfig,
  message: MessageConfig,
): string | null {
  return message.channel_id ?? config.channel_id;
}

export function hasSavedTargets(config: NotificationConfig): boolean {
  return (
    !!config.channel_id ||
    !!config.messages?.some((m) => m.channel_id || m.mention_role_id)
  );
}

export function clearSavedTargets(
  config: NotificationConfig,
): NotificationConfig {
  return {
    ...config,
    channel_id: null,
    messages: config.messages?.map((m) => ({
      ...m,
      channel_id: null,
      mention_role_id: null,
    })),
  };
}

export const DEFAULT_CHECK = 'default';

/** Check keys may not contain dots. */
export function checkKey(key: MessageConfig['key']): string {
  return key.replaceAll('.', '-');
}

/** The default channel, plus every post that is on and sets its own channel or role. */
export function permissionChecks(
  config: NotificationConfig,
  catalog: readonly NotificationCatalogItem[],
): CheckDescriptor[] {
  const check = (
    key: string,
    channel_id: string,
    role: string | null,
  ): CheckDescriptor => ({
    key,
    action: 'announcement',
    channel_id,
    role_ids: role ? [role] : [],
    include_rsvp: false,
    fallback: false,
  });
  const checks = config.channel_id
    ? [check(DEFAULT_CHECK, config.channel_id, null)]
    : [];
  for (const spec of catalog) {
    const message = messageFor(config, spec.key);
    if (!message?.enabled || deliveryOf(message, spec) === 'dm') continue;
    const channel = channelOf(config, message);
    if (channel && (message.channel_id || message.mention_role_id))
      checks.push(check(checkKey(spec.key), channel, message.mention_role_id));
  }
  return checks;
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

function dmStatus(message: MessageConfig): string {
  const choices = RECIPIENTS[message.key];
  return typeof choices === 'string' ? choices : choices[recipientsOf(message)];
}

/** What the message does now, e.g. "DM to the captain" or "Off". */
export function messageStatus(
  config: NotificationConfig,
  message: MessageConfig,
  spec: NotificationCatalogItem,
  discordLinked: boolean,
): string {
  if (!config.enabled || !message.enabled) return 'Off';
  const delivery = deliveryOf(message, spec);
  if (delivery !== 'dm' && !(discordLinked && channelOf(config, message)))
    return delivery === 'both'
      ? 'DMs are sent. The channel post is waiting for a channel.'
      : 'Waiting for a channel';
  const text =
    delivery === 'channel'
      ? POST
      : delivery === 'both'
        ? `${dmStatus(message)} and a channel post`
        : dmStatus(message);
  return spec.options.includes('lead_minutes')
    ? `${text}, ${LIST.format(leadsOf(message).map(leadLabel))} before`
    : text;
}

/** The options that take effect with the message's current settings. */
export function visibleOptions(
  message: MessageConfig,
  spec: NotificationCatalogItem,
): OptionKey[] {
  const delivery = deliveryOf(message, spec);
  return spec.options.filter((option) => {
    if (option === 'recipients') return delivery !== 'channel';
    if (option === 'channel' || option === 'role') return delivery !== 'dm';
    return true;
  });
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
