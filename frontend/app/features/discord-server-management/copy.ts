import { permissionLabel } from '~/features/discord-permissions/copy';
import { extractApiError } from '~/lib/apiError';
import { serverManagementErrorOf } from './api';
import {
  PermissionFlagSchema,
  type PermissionFlag,
  type ServerManagementError,
  type SetupChecklist,
  type SyncStatus,
} from './schemas';

export type RoleSlotKey = 'admin' | 'staff';

export const ROLE_LABELS: Record<RoleSlotKey, string> = {
  admin: 'DF Admin',
  staff: 'DF Staff',
};

export const ROLE_HOLDERS: Record<RoleSlotKey, string> = {
  admin: 'Owner and admins',
  staff: 'Staff',
};

export const ROLE_AUDIENCE: Record<RoleSlotKey, string> = {
  admin: 'the owner or an admin',
  staff: 'staff',
};

export const ROLE_RECIPIENTS: Record<RoleSlotKey, string> = {
  admin: 'the owner and admins',
  staff: 'rostered staff',
};

export const DEFAULT_MATRIX_FLAGS: readonly PermissionFlag[] = [
  'VIEW_CHANNEL',
  'CONNECT',
  'SPEAK',
  'MOVE_MEMBERS',
  'MUTE_MEMBERS',
  'DEAFEN_MEMBERS',
  'MANAGE_CHANNELS',
  'MANAGE_ROLES',
];

export const EXTRA_MATRIX_FLAGS: readonly PermissionFlag[] = [
  'SEND_MESSAGES',
  'READ_MESSAGE_HISTORY',
];

export const MATRIX_LABELS: Partial<Record<PermissionFlag, string>> = {
  VIEW_CHANNEL: 'View channel',
  CONNECT: 'Connect',
  SPEAK: 'Speak',
  MOVE_MEMBERS: 'Move members',
  MUTE_MEMBERS: 'Mute members',
  DEAFEN_MEMBERS: 'Deafen members',
  MANAGE_CHANNELS: 'Manage channels',
  MANAGE_ROLES: 'Manage permissions',
  SEND_MESSAGES: 'Send messages',
  READ_MESSAGE_HISTORY: 'Read message history',
};

export function matrixLabel(flag: PermissionFlag): string {
  return MATRIX_LABELS[flag] ?? permissionLabel(flag);
}

const FLAG_ORDER = PermissionFlagSchema.options;

/** Flags in `PermissionFlag` order, without duplicates. */
export function sortFlags(flags: Iterable<PermissionFlag>): PermissionFlag[] {
  const set = new Set(flags);
  return FLAG_ORDER.filter((flag) => set.has(flag));
}

export const COPY = {
  title: 'Server management',
  intro:
    'Let DraftForge give org admins and staff Discord powers inside chosen categories only.',
  readOnly:
    'Only the org owner and org admins can change server management. You can view it.',
  enable: 'Enable server management',
  enableHelp:
    'DraftForge gives DF Admin to the owner and admins and DF Staff to staff with a linked Discord account, and keeps them in sync.',
  disableTitle: 'Turn off server management?',
  disableBody:
    'DraftForge will remove DF Admin and DF Staff from everyone. Channels and permissions stay.',
  revoking: (left: number | null) =>
    left == null ? 'Removing roles…' : `Removing roles… (${left} left)`,
  staleTitle: 'This configuration belongs to a different Discord server',
  staleBody:
    "The org's Discord server changed after server management was set up. Reset to stop managing the old server, then set up this one.",
  resetTitle: 'Reset server management?',
  resetBody:
    'DraftForge stops managing the old server: it removes DF Admin and DF Staff from everyone there, removes its role overrides and forgets its categories. You can then set up this server.',
  grant: 'Grant server management',
  roles: 'Roles',
  categories: 'Categories',
  permissions: 'Permissions in managed categories',
  morePermissions: 'More permissions',
  fewerPermissions: 'Fewer permissions',
  muteHint:
    'A server mute follows the member out of the category until someone unmutes them in Discord.',
  sync: 'Sync',
  syncNow: 'Sync now',
  deletedInDiscord: 'Deleted in Discord',
  notSet: 'Not set',
  created: 'Created by DraftForge',
  adopted: 'Adopted',
  hasServerPermissions: 'has server-wide permissions',
  createRole: 'Create role',
  useExistingRole: 'Use existing role',
  replaceRole: 'Replace…',
  createCategory: 'Create category…',
  useExistingCategory: 'Use existing category',
  removeCategory: 'Remove',
  include: 'Include',
  excludedChannels: 'Excluded channels DraftForge leaves alone:',
  includePrivateBody:
    'This channel stays excluded until you include it, even if you can manage it in Discord. Including it lets DraftForge replace DF Admin and DF Staff overrides there; unrelated overrides stay.',
} as const;

export function aboveBotText(role: string, botRole: string | null): string {
  const bot = botRole ?? "the bot's role";
  return `Above the bot's top role${botRole ? ` ${botRole}` : ''}: in Server Settings → Roles, drag ${bot} above ${role}, then refresh.`;
}

export function adoptConfirmText(
  which: RoleSlotKey,
  count: number | null,
): string {
  const tail = `DraftForge becomes the authority for it: it removes the role from anyone who is not ${ROLE_AUDIENCE[which]} on this org roster and adds it to ${ROLE_RECIPIENTS[which]} with a verified Discord link.`;
  if (count == null)
    return `DraftForge could not count who already has this role. ${tail}`;
  return `${count} ${count === 1 ? 'member already has' : 'members already have'} this role. ${tail}`;
}

export const CLEAR_PERMISSIONS_TITLE =
  "Adopt and clear this role's server-wide permissions";

export function guildBitText(flag: PermissionFlag): string {
  return `The bot does not have ${matrixLabel(flag)}.`;
}

export function categoryDenyText(
  flag: PermissionFlag,
  category: string,
): string {
  return `The bot's role is denied ${matrixLabel(flag)} in ${category}: remove that override in Discord.`;
}

export function notAppliedText(category: string): string {
  return `Not applied in ${category}: someone with this permission there in Discord must save it.`;
}

type SetupKey = keyof SetupChecklist;

export const SETUP_LABELS: Record<SetupKey, string> = {
  verified_guild: 'Server verified',
  server_bits: 'Bot permissions',
  admin_role: 'DF Admin role',
  staff_role: 'DF Staff role',
  category: 'At least one category',
};

const SETUP_REASONS: Record<string, string> = {
  unverified_guild: 'complete Grant server management',
  stale_config: 'the org now uses a different Discord server',
  not_set: 'not set',
  missing_in_discord: 'deleted in Discord',
  bot_unavailable: 'the bot is not in the server',
  rate_limited: 'Discord is limiting requests, try again shortly',
  network_error: 'Discord could not be reached',
};

export function setupReasonText(reason: string | null): string | null {
  if (!reason) return null;
  if (reason.startsWith('missing: '))
    return `missing ${reason
      .slice('missing: '.length)
      .split(', ')
      .map(permissionLabel)
      .join(', ')}`;
  return SETUP_REASONS[reason] ?? reason.replaceAll('_', ' ');
}

export const ENABLE_REQUIRES: readonly SetupKey[] = [
  'verified_guild',
  'admin_role',
  'staff_role',
  'category',
];

export const SYNC_STATE_TEXT: Record<SyncStatus['state'], string> = {
  idle: 'Not synced yet',
  queued: 'Sync queued…',
  running: 'Syncing…',
  ok: 'Last synced',
  partial: 'Last sync finished with problems',
  failed: 'Last sync failed',
};

export const ERROR_TEXT: Record<ServerManagementError['code'], string> = {
  not_found: 'That organization or category no longer exists.',
  discord_account_unverified:
    'Log in with Discord again to verify your linked account.',
  role_held_by_bot: 'The bot holds that role. Choose a different role.',
  not_permitted: 'You do not have permission to do this.',
  role_already_set: 'That role is already set here.',
  role_being_revoked:
    'DraftForge is still removing that role for another org. Try again later or pick another role.',
  role_has_denies:
    'This role is denied permissions in the managed categories. Remove those overrides in Discord first.',
  unknown_id:
    'That Discord role or channel no longer exists. Refresh and try again.',
  management_disabled: 'Server management is off for this org.',
  bot_missing: 'The bot is not in the Discord server.',
  stale_config:
    'This configuration belongs to a different Discord server. Reset it first.',
  unverified_guild:
    'The Discord server is not verified. Complete Grant server management first.',
  setup_incomplete: 'Finish setup before enabling server management.',
  discord_authority_required:
    'Only someone who can manage this in Discord can hand it to DraftForge; ask them, or create a new one.',
  discord_account_unlinked:
    'Link your Discord account before handing Discord roles or categories to DraftForge.',
  role_has_permissions:
    'This role has server-wide permissions. In Server Settings → Roles → this role → Permissions, click Clear permissions, then try again.',
  role_has_overwrites:
    "Remove this role's overrides on these channels in Discord first.",
  role_managed:
    'This role is managed by an integration and cannot be used. Pick or create another role.',
  role_above_bot:
    "This role sits above the bot's top role. In Server Settings → Roles, drag the bot's role above it.",
  role_in_use:
    'That role is already used for the other DF role or another org.',
  confirm_required: 'Please confirm to continue.',
  not_category: 'That channel is not a category.',
  category_limit: 'This org already manages the maximum number of categories.',
  category_full: 'That category has no room for more channels.',
  category_in_use: 'Another org already manages that category.',
  category_not_empty:
    'The category still has channels, so DraftForge did not delete it in Discord.',
  guild_channel_limit: 'The Discord server has reached its channel limit.',
  guild_role_limit: 'The Discord server has reached its role limit.',
  sync_in_progress: 'A server sync or change is already in progress.',
  discord_error: 'Discord refused the change.',
  rate_limited: 'Too many requests. Try again shortly.',
  invalid_request: 'The request was not valid.',
  invalid_permissions: 'Some of those permissions cannot be managed.',
  job_in_progress:
    'Another channel action is already running. Wait for its report, then try again.',
  no_lobby:
    'No lobby channel is configured. Ask an org admin to pick one, or create a lobby with the team channels.',
  enqueue_failed: 'The action could not be queued. Refresh and try again.',
};

export function managementError(err: unknown): ServerManagementError | null {
  return serverManagementErrorOf(err);
}

export function errorText(
  err: unknown,
  fallback = 'Something went wrong',
): string {
  const body = serverManagementErrorOf(err);
  if (!body) return extractApiError(err) ?? fallback;
  const base = ERROR_TEXT[body.code];
  switch (body.code) {
    case 'role_has_overwrites':
    case 'role_has_denies':
      return body.channels?.length
        ? `${base} Channels: ${body.channels.join(', ')}.`
        : base;
    case 'role_has_permissions':
      return body.missing?.length
        ? `${base} (${body.missing.map(permissionLabel).join(', ')})`
        : base;
    case 'setup_incomplete':
      return body.missing?.length
        ? `${base} Missing: ${body.missing
            .map((m) => SETUP_LABELS[m as SetupKey] ?? m)
            .join(', ')}.`
        : base;
    case 'rate_limited':
      return body.retry_after
        ? `Too many requests. Try again in ${Math.ceil(body.retry_after)}s.`
        : base;
    case 'discord_error':
      return body.detail && body.detail !== base ? body.detail : base;
    default:
      return base;
  }
}
