import { describe, expect, it } from 'vitest';
import {
  CONFIG_STATUS_MESSAGES,
  GENERIC_CONFIG_STATUS_MESSAGE,
  configStatusBadge,
  configStatusMessage,
} from '../statusMessages';

const CODES = [
  'deadlock_preset_required',
  'hero_draft_preset_game_mismatch',
  'hero_draft_team_size_mismatch',
  'hero_draft_preset_unavailable',
  'hero_draft_preset_unknown',
  'hero_draft_preset_superseded',
  'hero_draft_preset_stale',
  'configuration_owner_mismatch',
];

describe('configStatusMessage', () => {
  it.each(CODES)('maps %s to a specific message', (code) => {
    expect(CONFIG_STATUS_MESSAGES[code]).toBeTruthy();
    expect(configStatusMessage(code)).toBe(CONFIG_STATUS_MESSAGES[code]);
    expect(configStatusMessage(code)).not.toBe(GENERIC_CONFIG_STATUS_MESSAGE);
  });

  it('uses the exact deadlock_preset_required text', () => {
    expect(configStatusMessage('deadlock_preset_required')).toBe(
      'Choose a Deadlock hero-draft preset in the event or tournament settings',
    );
  });

  it.each([null, undefined, '', 'something_else'])(
    'falls back to the generic message for %s',
    (code) => {
      expect(configStatusMessage(code)).toBe(GENERIC_CONFIG_STATUS_MESSAGE);
    },
  );

  it('does not resolve prototype keys', () => {
    expect(configStatusMessage('toString')).toBe(GENERIC_CONFIG_STATUS_MESSAGE);
  });
});

describe('configStatusBadge', () => {
  it('returns null without a status', () => {
    expect(configStatusBadge(null)).toBeNull();
    expect(configStatusBadge(undefined)).toBeNull();
  });

  it('labels current', () => {
    expect(
      configStatusBadge({
        state: 'current',
        resolved_preset_version: '1',
        code: null,
      }),
    ).toEqual({ label: 'Current', tone: 'ok' });
  });

  it('labels superseded with the resolved version', () => {
    expect(
      configStatusBadge({
        state: 'superseded',
        resolved_preset_version: '2',
        code: 'hero_draft_preset_superseded',
      }),
    ).toEqual({ label: 'Superseded by v2', tone: 'warn' });
  });

  it('labels stale', () => {
    expect(
      configStatusBadge({
        state: 'stale',
        resolved_preset_version: null,
        code: 'hero_draft_preset_stale',
      }),
    ).toEqual({ label: 'Preset withdrawn: choose another', tone: 'error' });
  });

  it('labels invalid with the code message', () => {
    expect(
      configStatusBadge({
        state: 'invalid',
        resolved_preset_version: null,
        code: 'hero_draft_preset_unknown',
      }),
    ).toEqual({
      label: CONFIG_STATUS_MESSAGES.hero_draft_preset_unknown,
      tone: 'error',
    });
  });

  it('labels unconfigured with deadlock_preset_required', () => {
    expect(
      configStatusBadge({
        state: 'unconfigured',
        resolved_preset_version: null,
        code: 'deadlock_preset_required',
      }),
    ).toEqual({ label: 'Required for Deadlock hero drafts', tone: 'warn' });
  });

  it('shows nothing for plain unconfigured', () => {
    expect(
      configStatusBadge({
        state: 'unconfigured',
        resolved_preset_version: null,
        code: null,
      }),
    ).toBeNull();
  });
});
