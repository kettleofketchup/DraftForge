import { useEffect, useId, useMemo, useState, type ReactNode } from 'react';
import {
  useFormState,
  useWatch,
  type Control,
  type UseFormReturn,
} from 'react-hook-form';

import { SecondaryButton } from '~/components/ui/buttons';
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Label } from '~/components/ui/label';
import { RadioGroup, RadioGroupItem } from '~/components/ui/radio-group';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '~/components/ui/select';
import { Switch } from '~/components/ui/switch';
import { setThemePreview } from '~/theme/inputs';
import {
  HEADING_FONT_OPTIONS,
  orgThemeNotes,
  RADIUS_OPTIONS,
} from '~/theme/orgTheme';
import { useOrgThemesAllowed, useThemePreviewed } from '~/theme/useViewerTheme';

import type { OrgThemeConfig } from './api.generated';
import { AppearancePreview } from './AppearancePreview';
import { ColorField } from './ColorField';
import {
  keepValid,
  SELECTABLE_THEMES,
  SITE_DEFAULT_VALUES,
  toUpdate,
  type AppearanceValues,
} from './form';

const BASES: readonly { value: AppearanceValues['base']; label: string }[] = [
  { value: 'default', label: 'Site default' },
  ...SELECTABLE_THEMES.map(({ id, name }) => ({ value: id, label: name })),
];

/** The form's theme, with the last usable value of a colour that is being typed. */
function useDraftTheme(
  control: Control<AppearanceValues>,
): OrgThemeConfig | null {
  const values = useWatch({ control }) as AppearanceValues;
  const [valid, setValid] = useState(() =>
    keepValid(values, SITE_DEFAULT_VALUES),
  );
  const next = keepValid(values, valid);
  const key = JSON.stringify(next);
  if (key !== JSON.stringify(valid)) setValid(next);
  // By content: the page preview must not restart on every render.
  return useMemo(() => toUpdate(JSON.parse(key) as AppearanceValues), [key]);
}

export function AppearanceFields({
  form,
}: {
  form: UseFormReturn<AppearanceValues>;
}) {
  const { control } = form;
  const theme = useDraftTheme(control);
  return (
    <Form {...form}>
      <div className="mt-4 flex flex-col gap-6">
        <BaseField control={control} />
        {theme && <Overrides control={control} theme={theme} />}
        <section className="flex flex-col gap-3">
          <h3 className="text-sm font-semibold">Preview</h3>
          <AppearancePreview theme={theme} />
          <PagePreview theme={theme} />
        </section>
        <FormError control={control} />
        {theme && (
          <SecondaryButton
            type="button"
            className="self-start"
            data-testid="appearance-reset"
            onClick={() =>
              form.reset(SITE_DEFAULT_VALUES, { keepDefaultValues: true })
            }
          >
            Reset to site default
          </SecondaryButton>
        )}
      </div>
    </Form>
  );
}

function BaseField({ control }: { control: Control<AppearanceValues> }) {
  const id = useId();
  return (
    <FormField
      control={control}
      name="base"
      render={({ field }) => (
        <FormItem>
          <FormLabel id={`${id}-label`} htmlFor={undefined}>
            Theme
          </FormLabel>
          <FormControl>
            <RadioGroup
              aria-labelledby={`${id}-label`}
              value={field.value}
              onValueChange={field.onChange}
              className="flex flex-wrap gap-x-6 gap-y-3"
            >
              {BASES.map(({ value, label }) => (
                <div key={value} className="flex items-center gap-2">
                  <RadioGroupItem
                    id={`${id}-${value}`}
                    value={value}
                    data-testid={`appearance-base-${value}`}
                  />
                  <Label htmlFor={`${id}-${value}`}>{label}</Label>
                </div>
              ))}
            </RadioGroup>
          </FormControl>
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

function Overrides({
  control,
  theme,
}: {
  control: Control<AppearanceValues>;
  theme: OrgThemeConfig;
}): ReactNode {
  const notes = useMemo(() => orgThemeNotes(theme), [theme]);
  return (
    <>
      <ColorField
        control={control}
        name="primary"
        label="Main colour"
        help="Main buttons, links and active tabs."
        theme={theme}
        notes={notes.primary}
      />
      <ColorField
        control={control}
        name="accent"
        label="Second colour"
        help="Secondary buttons, selections and highlights."
        theme={theme}
        notes={notes.accent}
      />
      <ColorField
        control={control}
        name="background_tint"
        label="Background tint"
        help="Tints the dark background slightly. It never makes it lighter."
        theme={theme}
      />
      <div className="grid gap-6 sm:grid-cols-2">
        <OptionField
          control={control}
          name="radius"
          label="Corners"
          options={RADIUS_OPTIONS}
        />
        <OptionField
          control={control}
          name="heading_font"
          label="Heading font"
          options={HEADING_FONT_OPTIONS}
        />
      </div>
    </>
  );
}

const THEME_VALUE = 'theme-default';

function OptionField({
  control,
  name,
  label,
  options,
}: {
  control: Control<AppearanceValues>;
  name: 'radius' | 'heading_font';
  label: string;
  options: readonly { value: string; label: string }[];
}) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <Select
            value={field.value ?? THEME_VALUE}
            onValueChange={(value) =>
              field.onChange(value === THEME_VALUE ? null : value)
            }
          >
            <FormControl>
              <SelectTrigger
                className="w-full"
                data-testid={`appearance-${name}`}
              >
                <SelectValue />
              </SelectTrigger>
            </FormControl>
            <SelectContent>
              <SelectItem value={THEME_VALUE}>Theme default</SelectItem>
              {options.map((option) => (
                <SelectItem key={option.value} value={option.value}>
                  {option.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

/** The preview itself is the switch's state, so leaving the page also turns it off. */
function PagePreview({ theme }: { theme: OrgThemeConfig | null }) {
  const id = useId();
  const allowed = useOrgThemesAllowed();
  const previewed = useThemePreviewed();
  useEffect(() => {
    if (previewed) setThemePreview({ theme });
  }, [previewed, theme]);
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-3">
        <Switch
          id={id}
          checked={previewed}
          onCheckedChange={(on) => setThemePreview(on ? { theme } : undefined)}
          data-testid="appearance-page-preview"
        />
        <Label htmlFor={id}>Preview on this page</Label>
      </div>
      {!allowed && (
        <p
          className="text-sm text-muted-foreground"
          data-testid="appearance-opted-out"
        >
          Organization themes are turned off in this browser, so you will only
          see this theme in the preview. You can turn them on again on the
          Themes page.
        </p>
      )}
    </div>
  );
}

function FormError({ control }: { control: Control<AppearanceValues> }) {
  const { errors } = useFormState({ control });
  const message = errors.root?.server?.message;
  if (!message) return null;
  return (
    <p
      role="alert"
      className="text-sm text-destructive"
      data-testid="appearance-error"
    >
      {message}
    </p>
  );
}
