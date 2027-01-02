import type { CSSProperties } from 'react';
import type { Control } from 'react-hook-form';

import { SecondaryButton } from '~/components/ui/buttons';
import {
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import { buildOrgThemeVars, type OrgThemeNote } from '~/theme/orgTheme';

import type { OrgThemeConfig } from './api.generated';
import {
  normalizeHex,
  type AppearanceValues,
  type ColorFieldName,
} from './form';

/** What each colour looks like in the theme itself, and as text once corrected. */
const TOKENS: Record<ColorFieldName, { fill: string; text: string }> = {
  primary: { fill: 'var(--primary-fill)', text: 'var(--primary)' },
  accent: { fill: 'var(--interactive)', text: 'var(--interactive)' },
  background_tint: { fill: 'var(--background)', text: 'var(--foreground)' },
};

/** Where the browser's picker opens while the theme's own colour is in use. */
const PICKER_START = '#808080';

const SIMILAR_NAMES = {
  success: 'success',
  warning: 'warning',
  error: 'error',
  dire: 'Dire',
  radiant: 'Radiant',
  turn: 'turn',
} as const;

function similarSentence(notes: readonly OrgThemeNote[]): string | null {
  const names = notes.flatMap((note) =>
    typeof note === 'object' ? [SIMILAR_NAMES[note.similarTo]] : [],
  );
  if (names.length === 0) return null;
  const list = new Intl.ListFormat('en-GB').format(names);
  return `This is close to the ${list} ${names.length > 1 ? 'colours' : 'colour'}. People may mix them up.`;
}

function ColorNotes({
  notes,
  theme,
  text,
}: {
  notes: readonly OrgThemeNote[];
  theme: OrgThemeConfig;
  text: string;
}) {
  const similar = similarSentence(notes);
  return (
    <div aria-live="polite" className="text-sm text-muted-foreground">
      {notes.includes('text-lightened') && (
        <p>
          Text and links use a lighter shade{' '}
          <span
            aria-hidden
            data-theme={theme.base}
            className="inline-block size-3 rounded-sm border align-middle"
            style={
              {
                ...buildOrgThemeVars(theme),
                backgroundColor: text,
              } as CSSProperties
            }
          />{' '}
          so they stay readable.
        </p>
      )}
      {notes.includes('label-dark') && <p>Button text switched to black.</p>}
      {notes.includes('fill-outlined') && (
        <p>A dark button gets an outline so it stands out.</p>
      )}
      {notes.includes('fill-adjusted') && (
        <p>Buttons use a nearby shade so their text stays readable.</p>
      )}
      {similar && <p>{similar}</p>}
    </div>
  );
}

export function ColorField({
  control,
  name,
  label,
  help,
  theme,
  notes = [],
}: {
  control: Control<AppearanceValues>;
  name: ColorFieldName;
  label: string;
  help: string;
  /** The theme as the preview shows it, with the last usable colours. */
  theme: OrgThemeConfig;
  notes?: readonly OrgThemeNote[];
}) {
  const { fill, text } = TOKENS[name];
  return (
    <FormField
      control={control}
      name={name}
      render={({ field, fieldState }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <div className="flex flex-wrap items-center gap-2">
            <span
              data-theme={theme.base}
              className="relative size-9 shrink-0 rounded-md border border-field has-focus-visible:ring-[3px] has-focus-visible:ring-focus-halo"
              style={{ backgroundColor: theme[name] ?? fill }}
            >
              <input
                type="color"
                aria-label={`Pick ${label.toLowerCase()}`}
                data-testid={`appearance-${name}-picker`}
                className="absolute inset-0 size-full cursor-pointer opacity-0"
                value={theme[name] ?? PICKER_START}
                onChange={(e) => field.onChange(e.target.value)}
              />
            </span>
            <FormControl>
              <Input
                {...field}
                value={field.value ?? ''}
                placeholder="Theme colour"
                autoComplete="off"
                spellCheck={false}
                data-testid={`appearance-${name}`}
                className="w-36 font-mono"
                onBlur={() => {
                  const hex = field.value && normalizeHex(field.value);
                  if (hex && hex !== field.value) field.onChange(hex);
                  field.onBlur();
                }}
              />
            </FormControl>
            {field.value !== null && (
              <SecondaryButton
                type="button"
                size="sm"
                aria-label={`Use theme colour for ${label.toLowerCase()}`}
                data-testid={`appearance-${name}-clear`}
                onClick={() => field.onChange(null)}
              >
                Use theme colour
              </SecondaryButton>
            )}
          </div>
          <FormDescription>{help}</FormDescription>
          <FormMessage />
          {!fieldState.error && (
            <ColorNotes notes={notes} theme={theme} text={text} />
          )}
        </FormItem>
      )}
    />
  );
}
