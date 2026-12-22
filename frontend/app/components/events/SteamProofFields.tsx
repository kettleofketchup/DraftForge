/**
 * Steam ID and staff-validated proof requirements (#505), rendered inside
 * ApprovalConfigSection for events, series and org defaults.
 */

import { useWatch, type Control } from 'react-hook-form';
import type { z } from 'zod';

import { GAME_TYPE } from '~/components/game/constants';
import {
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import { EVENT_SECTION_FIELDS } from './form/settingsFields';
import { PROOF_MAX_AGE_DAYS_MAX, type discordConfigSchema } from './schemas';

type SteamProofFieldValues = z.input<typeof discordConfigSchema> & {
  game_type: number;
};
type ToggleName =
  | 'require_steam_id_for_steam_games'
  | 'require_steam_id_when_skill_gated'
  | 'require_validated_proof';

const META = EVENT_SECTION_FIELDS.approval;

function Toggle({
  control,
  name,
}: {
  control: Control<SteamProofFieldValues>;
  name: ToggleName;
}) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem className="flex items-start gap-3 space-y-0">
          <FormControl>
            <input
              type="checkbox"
              checked={!!field.value}
              onChange={field.onChange}
              data-testid={`${name}-toggle`}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-border accent-primary"
            />
          </FormControl>
          <div>
            <FormLabel className="text-sm font-medium cursor-pointer">
              {META[name]?.label}
            </FormLabel>
            <FormDescription className="text-xs">
              {META[name]?.description}
            </FormDescription>
          </div>
        </FormItem>
      )}
    />
  );
}

export function SteamProofFields({
  control,
}: {
  control: Control<SteamProofFieldValues>;
}) {
  const proofRequired = useWatch({ control, name: 'require_validated_proof' });
  // Skill gates and proof are Dota-only; other games keep the stored values.
  const isDota = useWatch({ control, name: 'game_type' }) === GAME_TYPE.DOTA2;

  return (
    <div className="space-y-4" data-testid="steam-proof-fields">
      <h4 className="text-sm font-semibold text-foreground">
        Steam ID and proof
      </h4>
      <Toggle control={control} name="require_steam_id_for_steam_games" />
      {isDota && (
        <Toggle control={control} name="require_steam_id_when_skill_gated" />
      )}
      {isDota && <Toggle control={control} name="require_validated_proof" />}
      {isDota && proofRequired && (
        <FormField
          control={control}
          name="proof_max_age_days"
          render={({ field }) => (
            <FormItem className="ml-7">
              <FormLabel className="text-sm">
                {META.proof_max_age_days?.label}
              </FormLabel>
              <FormControl>
                <Input
                  type="number"
                  min={1}
                  max={PROOF_MAX_AGE_DAYS_MAX}
                  value={field.value ?? ''}
                  onChange={(e) => {
                    const v = e.target.value;
                    field.onChange(v === '' ? undefined : parseInt(v, 10));
                  }}
                  data-testid="proof-max-age-days"
                  className="w-32"
                />
              </FormControl>
              <FormDescription className="text-xs">
                {META.proof_max_age_days?.description}
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
      )}
    </div>
  );
}
