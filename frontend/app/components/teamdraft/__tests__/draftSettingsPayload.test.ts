import { describe, expect, it } from 'vitest';
import {
  DraftOptionsSchema,
  DraftSettingsFormSchema,
  draftSettingsFormToEventFields,
  draftSettingsFormToPatch,
  draftSettingsToFormInput,
  eventFieldsToDraftSettingsFormInput,
  shouldSendHeroDraftConfig,
} from '~/components/teamdraft/schemas';

const SELECTION = {
  schema_version: 1,
  preset_key: 'deadlock-16',
  preset_version: '1',
};

const form = (isDirty: boolean) => ({
  getFieldState: () => ({ isDirty }),
});

describe('hero_draft_config in draft settings payloads', () => {
  const values = DraftSettingsFormSchema.parse({
    hero_draft_config: SELECTION,
  });

  it('omits hero_draft_config unless asked to include it', () => {
    expect(draftSettingsFormToPatch(values)).not.toHaveProperty(
      'hero_draft_config',
    );
    expect(draftSettingsFormToEventFields(values)).not.toHaveProperty(
      'hero_draft_config',
    );
  });

  it('includes the selection when asked', () => {
    const opts = { includeHeroDraftConfig: true };
    expect(draftSettingsFormToPatch(values, opts).hero_draft_config).toEqual(
      SELECTION,
    );
    expect(
      draftSettingsFormToEventFields(values, opts).hero_draft_config,
    ).toEqual(SELECTION);
    expect(
      draftSettingsFormToEventFields(DraftSettingsFormSchema.parse({}), opts)
        .hero_draft_config,
    ).toBeNull();
  });

  it('refuses to send an invalid stored selection', () => {
    const invalid = DraftSettingsFormSchema.parse({
      hero_draft_config: { preset_key: 'withdrawn-x' },
    });
    expect(() =>
      draftSettingsFormToPatch(invalid, { includeHeroDraftConfig: true }),
    ).toThrow();
  });

  it('reads the stored selection, including an unparseable one', () => {
    const raw = { preset_key: 'withdrawn-x', extra: true };
    expect(
      draftSettingsToFormInput({ hero_draft_config: raw }).hero_draft_config,
    ).toEqual(raw);
    expect(
      eventFieldsToDraftSettingsFormInput({ hero_draft_config: SELECTION })
        .hero_draft_config,
    ).toEqual(SELECTION);
    expect(draftSettingsToFormInput(null).hero_draft_config).toBeNull();
  });

  it('response schemas still parse an arbitrary stored selection', () => {
    const parsed = DraftOptionsSchema.parse({
      timer_enabled: true,
      grace_time_ms: 1000,
      reserve_time_ms: 0,
      timeout_action: 'skip_turn',
      hero_draft_config: { nonsense: 1 },
    });
    expect(parsed.hero_draft_config).toEqual({ nonsense: 1 });
  });
});

describe('shouldSendHeroDraftConfig', () => {
  it('create sends only a user pick', () => {
    expect(shouldSendHeroDraftConfig('create', form(true), false)).toBe(false);
    expect(shouldSendHeroDraftConfig('create', form(false), true)).toBe(true);
  });

  it('edit sends only a dirty field', () => {
    expect(shouldSendHeroDraftConfig('edit', form(false), true)).toBe(false);
    expect(shouldSendHeroDraftConfig('edit', form(true), false)).toBe(true);
  });
});
