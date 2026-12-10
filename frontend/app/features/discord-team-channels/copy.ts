import { ZodError } from 'zod';
import { serverManagementErrorOf } from '~/features/discord-server-management/api';
import { errorText as managementErrorText } from '~/features/discord-server-management/copy';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import type { JobStatus, MoveOutcome } from './schemas';

const log = getLogger('DiscordTeamChannels');

export const ACTION_TEXT: Record<JobStatus['kind'], string> = {
  create: 'Creating team channels',
  remove: 'Removing team channels',
  move_to_teams: 'Moving players to team channels',
  move_to_lobby: 'Returning players to the lobby',
};

export const OUTCOME_TEXT: Record<MoveOutcome['outcome'], string> = {
  moved: 'Moved',
  not_in_voice: 'Not in voice',
  not_in_guild: 'Not in the server',
  outside_category: 'Outside category',
  no_discord: 'No verified Discord link',
  no_team_channel: 'No team channel',
  no_lobby: 'No lobby',
  bot_cannot_move_here: 'Bot cannot move here',
  failed: 'Failed',
};

const CHANNEL_OUTCOME_TEXT: Record<string, string> = {
  created: 'Created',
  existing: 'Already there',
  deleted: 'Removed',
  missing: 'Already gone',
  occupied: 'Occupied, retrying later',
  occupancy_unknown: 'Voice presence is unknown; retry later',
  pending_delete: 'Removal scheduled',
  abandoned: 'Removal needs manual attention',
  failed: 'Failed',
  record_failed:
    'Could not save the channel record; check Discord before retrying',
  ownership_unverified: 'Channel ownership could not be verified; left alone',
  channel_not_authorized: 'Channel is no longer authorized; left alone',
  authority_changed: 'Configuration changed; refresh before retrying',
  category_overwrites_exceed_bot:
    'Category permissions exceed the bot permissions; ask an org admin to review setup',
  skipped: 'Skipped',
};

const JOB_ERROR_TEXT: Record<string, string> = {
  bot_missing:
    'The bot is not in the Discord server. Ask an org admin to reconnect it.',
  sync_in_progress:
    'A server sync is in progress. Wait for it to finish and try again.',
  plan_unavailable:
    'The channel configuration changed or is unavailable. Refresh and ask an org admin to review setup.',
  authority_changed:
    'Configuration changed during this action. Refresh before retrying.',
  category_missing:
    'The category was deleted in Discord. Ask an org admin to pick another category.',
  category_full:
    'The category has no room for more channels. Pick another category.',
  category_overwrites_exceed_bot:
    CHANNEL_OUTCOME_TEXT.category_overwrites_exceed_bot,
  missing_permissions:
    'The bot is missing Discord permissions. Ask an org admin to review server management.',
  rate_limited: 'Discord is limiting requests. Wait a moment and try again.',
  missing_access:
    'The bot cannot see that channel. Ask an org admin to review server management.',
  guild_channel_limit: 'The Discord server has reached its channel limit.',
  not_found: 'The channel no longer exists in Discord.',
  http_error: 'Discord could not be reached. Try again shortly.',
  auth: 'The bot could not authenticate with Discord.',
  failed: 'The action failed. Check the report before trying again.',
};

export function jobErrorText(code: string): string {
  return JOB_ERROR_TEXT[code] ?? code.replaceAll('_', ' ');
}

export function channelOutcomeText(outcome: string): string {
  return CHANNEL_OUTCOME_TEXT[outcome] ?? jobErrorText(outcome);
}

export function moveDetailText(detail: string): string {
  return detail === 'unmute_failed'
    ? 'Moved, but could not unmute; unmute this player in Discord'
    : (JOB_ERROR_TEXT[detail] ?? detail);
}

export function errorText(
  err: unknown,
  fallback = 'Discord action failed',
): string {
  if (err instanceof ZodError) {
    log.error('dsm_team_channels_contract_error', { error: err });
    return 'The server returned an unexpected response. Refresh and report this problem.';
  }
  const body = serverManagementErrorOf(err);
  if (body) return managementErrorText(err, fallback);
  return extractApiError(err) ?? fallback;
}
