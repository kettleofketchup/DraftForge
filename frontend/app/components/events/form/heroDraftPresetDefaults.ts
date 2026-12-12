import type {
  ConfigurationStatus,
  PresetSelection,
} from '~/components/herodraft/configuration/schemas.generated';
import { HeroDraftSelectionWriteSchema } from '~/components/teamdraft/schemas';

/** `undefined`: defaults unavailable; null: no default for that game. */
export type HeroDraftPresetDefault = (
  gameType: number,
) => PresetSelection | null | undefined;

type StoredDefaults = {
  game_type: number;
  hero_draft_config?: unknown;
  hero_draft_config_status?: ConfigurationStatus;
};

/** The stored selection, moved to its reviewed successor when superseded. */
export function currentDefaultSelection(
  defaults: StoredDefaults | undefined | null,
): PresetSelection | null {
  const parsed = HeroDraftSelectionWriteSchema.safeParse(
    defaults?.hero_draft_config ?? null,
  );
  if (!parsed.success || parsed.data === null) return null;
  const status = defaults?.hero_draft_config_status;
  if (status?.state === 'superseded' && status.resolved_preset_version) {
    return { ...parsed.data, preset_version: status.resolved_preset_version };
  }
  return parsed.data;
}

export function presetDefaultFrom(
  defaults: StoredDefaults | undefined,
): HeroDraftPresetDefault {
  return (gameType) => {
    if (!defaults) return undefined;
    if (defaults.game_type !== gameType) return null;
    return currentDefaultSelection(defaults);
  };
}
