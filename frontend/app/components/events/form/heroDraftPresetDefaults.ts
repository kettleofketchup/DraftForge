import type { PresetSelection } from '~/components/herodraft/configuration/schemas.generated';
import { HeroDraftSelectionWriteSchema } from '~/components/teamdraft/schemas';

/** `undefined`: defaults unavailable; null: no default for that game. */
export type HeroDraftPresetDefault = (
  gameType: number,
) => PresetSelection | null | undefined;

export function presetDefaultFrom(
  defaults: { game_type: number; hero_draft_config?: unknown } | undefined,
): HeroDraftPresetDefault {
  return (gameType) => {
    if (!defaults) return undefined;
    if (defaults.game_type !== gameType) return null;
    const parsed = HeroDraftSelectionWriteSchema.safeParse(
      defaults.hero_draft_config ?? null,
    );
    return parsed.success ? parsed.data : null;
  };
}
