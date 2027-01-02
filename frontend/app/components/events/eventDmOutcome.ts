import type { DiscordEventState } from './schemas/discordState';

type EventDm = Pick<
  DiscordEventState['dms'][number],
  'delivered' | 'can_send' | 'status' | 'error_code'
>;

export interface EventDmOutcome {
  state: 'delivered' | 'failed' | 'unconfirmed' | 'no_discord' | 'pending';
  label: string;
  reason: string;
}

const REFUSAL_REASONS: Record<number, string> = {
  10013: 'Discord account not found',
  50007: 'Member does not accept DMs from the bot',
  50278: 'Member shares no Discord server with the bot',
};

export function eventDmOutcome(dm: EventDm): EventDmOutcome {
  if (dm.delivered) {
    return { state: 'delivered', label: 'Delivered', reason: '' };
  }
  if (dm.status === 'failed') {
    return {
      state: 'failed',
      label: 'Failed',
      reason:
        REFUSAL_REASONS[dm.error_code ?? 0] ??
        'Discord did not accept the message',
    };
  }
  if (dm.status === 'unknown') {
    return {
      state: 'unconfirmed',
      label: 'Unconfirmed',
      reason: 'Discord did not confirm delivery',
    };
  }
  if (dm.status === 'skipped_no_discord' || !dm.can_send) {
    return {
      state: 'no_discord',
      label: 'No Discord',
      reason: 'User has no Discord',
    };
  }
  return { state: 'pending', label: 'Pending', reason: 'Pending delivery' };
}
