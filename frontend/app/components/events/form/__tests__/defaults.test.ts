import { describe, expect, it } from 'vitest';
import { discordResetValues } from '../defaults';

const admissionDefaults = {
  ineligible_signup_handling: 'pending_approval',
  refusal_fix_channel_id: '',
  refusal_fix_label: 'Ask an event host',
  refusal_fix_host_fallback: true,
} as const;

const configuredAdmission = {
  ineligible_signup_handling: 'refuse',
  refusal_fix_channel_id: '123456789012345678',
  refusal_fix_label: 'Ask for help',
  refusal_fix_host_fallback: false,
} as const;

describe('discordResetValues admission configuration', () => {
  it('preserves all four configured values through repeated resets', () => {
    const source = { ...discordResetValues(null), ...configuredAdmission };
    const reset = discordResetValues(source);
    expect(reset).toMatchObject(configuredAdmission);
    expect(discordResetValues(reset)).toMatchObject(configuredAdmission);
  });

  it.each([undefined, null, {}])('fills missing settings for %s', (source) => {
    expect(discordResetValues(source)).toMatchObject(admissionDefaults);
  });
});
