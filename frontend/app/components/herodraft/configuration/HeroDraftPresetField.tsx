import { AlertTriangle, Info } from 'lucide-react';
import { useFormContext } from 'react-hook-form';
import {
  GAME_LABEL,
  GAME_TYPE,
  type GameTypeValue,
} from '~/components/game/constants';
import { HeroDraftSelectionWriteSchema } from '~/components/teamdraft/schemas';
import { Badge } from '~/components/ui/badge';
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '~/components/ui/select';
import { HeroDraftPresetDetails } from './HeroDraftPresetDetails';
import { presetOptionLabel, presetValue, selectionValue } from './presetLabels';
import { useHeroDraftOptions } from './queries';
import type {
  ConfigurationStatus,
  PresetSelection,
  SupportedOptions,
  SupportedPreset,
} from './schemas.generated';
import {
  configStatusBadge,
  configStatusMessage,
  type ConfigStatusTone,
} from './statusMessages';

const DEFAULT_VALUE = '__default__';
const STORED_VALUE = '__stored__';

const BADGE_VARIANT = {
  ok: 'secondary',
  warn: 'outline',
  error: 'destructive',
} as const satisfies Record<ConfigStatusTone, string>;

export interface HeroDraftPresetFieldProps {
  name: string;
  gameType: number;
  status?: ConfigurationStatus | null;
  disabled?: boolean;
  peoplePerTeam?: number;
  autoCreate?: boolean;
  onUserPick?: () => void;
}

interface Resolved {
  selection: PresetSelection | null;
  preset: SupportedPreset | undefined;
  stored: 'none' | 'invalid' | 'pending' | 'unlisted' | 'listed';
}

function resolve(
  value: unknown,
  presets: SupportedPreset[] | undefined,
): Resolved {
  const parsed = HeroDraftSelectionWriteSchema.safeParse(value ?? null);
  if (!parsed.success) {
    return { selection: null, preset: undefined, stored: 'invalid' };
  }
  const selection = parsed.data;
  if (!selection) return { selection, preset: undefined, stored: 'none' };
  if (!presets) return { selection, preset: undefined, stored: 'pending' };
  const key = selectionValue(selection);
  const preset = presets.find((p) => presetValue(p) === key);
  return { selection, preset, stored: preset ? 'listed' : 'unlisted' };
}

function gameLabel(gameType: number): string {
  return GAME_LABEL[gameType as GameTypeValue] ?? 'this game';
}

function UnavailableNotice({
  gameType,
  options,
}: {
  gameType: number;
  options?: SupportedOptions;
}) {
  return (
    <div
      role="status"
      data-testid="hero-draft-preset-unavailable"
      className="flex gap-2 rounded-md border border-dashed p-3 text-sm text-muted-foreground"
    >
      <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
      {options ? (
        <div className="space-y-1">
          <p>No {gameLabel(gameType)} hero-draft presets are available.</p>
          {options.blockers.length > 0 && (
            <ul className="list-disc pl-4 text-xs">
              {options.blockers.map((b) => (
                <li key={b.code}>{b.detail}</li>
              ))}
            </ul>
          )}
        </div>
      ) : (
        <p>Hero-draft presets could not be loaded.</p>
      )}
    </div>
  );
}

export function HeroDraftPresetField({
  name,
  gameType,
  status,
  disabled,
  peoplePerTeam,
  autoCreate,
  onUserPick,
}: HeroDraftPresetFieldProps) {
  const { control } = useFormContext();
  const options = useHeroDraftOptions(gameType);
  const badge = configStatusBadge(status);

  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => {
        const data = options.data;
        const presets = data?.presets ?? [];
        const loaded = data !== undefined && !options.isError;
        const resolved = resolve(field.value, loaded ? presets : undefined);
        const defaultPreset = data?.current_default
          ? presets.find(
              (p) => presetValue(p) === selectionValue(data.current_default!),
            )
          : undefined;
        const hasDefault = data?.current_default != null;
        const selectValue =
          resolved.stored === 'invalid' || resolved.stored === 'unlisted'
            ? STORED_VALUE
            : resolved.preset
              ? presetValue(resolved.preset)
              : hasDefault
                ? DEFAULT_VALUE
                : '';
        const shown =
          resolved.preset ?? (hasDefault ? defaultPreset : undefined);
        const catalog = shown
          ? data?.catalogs.find(
              (c) =>
                c.key === shown.catalog_key &&
                c.version === shown.catalog_version,
            )
          : undefined;
        const unavailable =
          options.isError ||
          (data !== undefined &&
            (data.availability === 'unavailable' || presets.length === 0));
        const coverage =
          data?.blockers.filter((b) => b.kind === 'coverage') ?? [];

        const onValueChange = (value: string) => {
          if (value === STORED_VALUE) return;
          if (value === DEFAULT_VALUE) {
            field.onChange(null);
          } else {
            const picked = presets.find((p) => presetValue(p) === value);
            if (!picked) return;
            field.onChange({
              schema_version: 1,
              preset_key: picked.key,
              preset_version: picked.version,
            } satisfies PresetSelection);
          }
          onUserPick?.();
        };

        return (
          <FormItem>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <FormLabel>Hero draft preset</FormLabel>
              {badge && (
                <Badge
                  variant={BADGE_VARIANT[badge.tone]}
                  data-testid="hero-draft-preset-status"
                >
                  {badge.label}
                </Badge>
              )}
            </div>
            {options.isPending ? (
              <p
                data-testid="hero-draft-preset-loading"
                className="text-sm text-muted-foreground"
              >
                Loading presets…
              </p>
            ) : unavailable ? (
              <UnavailableNotice gameType={gameType} options={data} />
            ) : (
              <Select
                value={selectValue}
                onValueChange={onValueChange}
                disabled={disabled}
              >
                <FormControl>
                  <SelectTrigger
                    data-testid="hero-draft-preset-select"
                    className="w-full"
                    onBlur={field.onBlur}
                  >
                    <SelectValue placeholder="Choose a preset" />
                  </SelectTrigger>
                </FormControl>
                <SelectContent>
                  {resolved.stored === 'invalid' && (
                    <SelectItem value={STORED_VALUE} disabled>
                      Invalid stored preset
                    </SelectItem>
                  )}
                  {resolved.stored === 'unlisted' && resolved.selection && (
                    <SelectItem value={STORED_VALUE} disabled>
                      Unlisted stored preset ({resolved.selection.preset_key} v
                      {resolved.selection.preset_version})
                    </SelectItem>
                  )}
                  {hasDefault && (
                    <SelectItem value={DEFAULT_VALUE}>
                      {defaultPreset
                        ? `Default — ${presetOptionLabel(defaultPreset)}`
                        : 'Default'}
                    </SelectItem>
                  )}
                  {presets.map((p) => (
                    <SelectItem key={presetValue(p)} value={presetValue(p)}>
                      {p === defaultPreset
                        ? `${presetOptionLabel(p)} (pinned to v${p.version})`
                        : presetOptionLabel(p)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
            {(resolved.stored === 'invalid' ||
              resolved.stored === 'unlisted') && (
              <p
                data-testid="hero-draft-preset-invalid"
                className="text-xs text-destructive"
              >
                {configStatusMessage(status?.code)}
              </p>
            )}
            {gameType === GAME_TYPE.DEADLOCK && autoCreate && (
              <p
                data-testid="hero-draft-preset-required"
                className="text-xs text-muted-foreground"
              >
                Required for Deadlock hero drafts while auto-create is on.
              </p>
            )}
            {resolved.preset &&
              peoplePerTeam !== undefined &&
              peoplePerTeam !== resolved.preset.team_size && (
                <p
                  data-testid="hero-draft-preset-team-size"
                  className="text-xs text-destructive"
                >
                  This preset needs {resolved.preset.team_size} players per team
                </p>
              )}
            {!unavailable && shown && (
              <HeroDraftPresetDetails preset={shown} catalog={catalog} />
            )}
            {!unavailable && coverage.length > 0 && (
              <ul
                data-testid="hero-draft-preset-notices"
                className="space-y-1 text-xs text-muted-foreground"
              >
                {coverage.map((b) => (
                  <li key={b.code} className="flex gap-1.5">
                    <Info className="mt-0.5 size-3 shrink-0" aria-hidden />
                    <span>{b.detail}</span>
                  </li>
                ))}
              </ul>
            )}
            <FormMessage />
          </FormItem>
        );
      }}
    />
  );
}
