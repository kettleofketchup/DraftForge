import type { ConfigurationStatus } from './schemas.generated';

export const GENERIC_CONFIG_STATUS_MESSAGE =
  'The hero-draft preset cannot be used; check the event or tournament settings';

export const CONFIG_STATUS_MESSAGES: Readonly<Record<string, string>> =
  Object.freeze({
    deadlock_preset_required:
      'Choose a Deadlock hero-draft preset in the event or tournament settings',
    hero_draft_preset_game_mismatch:
      'This preset is for a different game; choose a preset for this game',
    hero_draft_team_size_mismatch:
      "This preset's team size does not match the players per team",
    hero_draft_preset_unavailable:
      'This hero-draft preset is not available; choose another',
    hero_draft_preset_unknown:
      'The stored hero-draft preset is not recognized; choose another',
    hero_draft_preset_superseded:
      'A newer version of this hero-draft preset is available',
    hero_draft_preset_stale:
      'This hero-draft preset was withdrawn; choose another',
    configuration_owner_mismatch:
      'This hero-draft configuration belongs to a different event or tournament',
  });

export function configStatusMessage(code: string | null | undefined): string {
  if (code && Object.hasOwn(CONFIG_STATUS_MESSAGES, code)) {
    return CONFIG_STATUS_MESSAGES[code]!;
  }
  return GENERIC_CONFIG_STATUS_MESSAGE;
}

export type ConfigStatusTone = 'ok' | 'warn' | 'error';

export interface ConfigStatusBadge {
  label: string;
  tone: ConfigStatusTone;
}

export function configStatusBadge(
  status: ConfigurationStatus | null | undefined,
): ConfigStatusBadge | null {
  if (!status) return null;
  switch (status.state) {
    case 'current':
      return { label: 'Current', tone: 'ok' };
    case 'superseded':
      return {
        label: `Superseded by v${status.resolved_preset_version ?? '?'}`,
        tone: 'warn',
      };
    case 'stale':
      return { label: 'Preset withdrawn: choose another', tone: 'error' };
    case 'invalid':
      return { label: configStatusMessage(status.code), tone: 'error' };
    case 'unconfigured':
      return status.code === 'deadlock_preset_required'
        ? { label: 'Required for Deadlock hero drafts', tone: 'warn' }
        : null;
  }
}
