import { z } from 'zod';

import { themeDef } from '~/theme/registry';

import {
  OrgThemeUpdateSchema,
  type OrgThemeConfig,
  type OrgThemeUpdate,
} from './api.generated';

const { base, radius, heading_font } = OrgThemeUpdateSchema.shape;

export const SELECTABLE_THEMES = base.options.map((id) => ({
  id,
  name: themeDef(id).name,
}));

export const COLOR_FIELDS = ['primary', 'accent', 'background_tint'] as const;
export type ColorFieldName = (typeof COLOR_FIELDS)[number];

const COLOR_MESSAGE = 'Use a colour like #1a2b3c.';

/** `#rrggbb` in lower case, or null for anything that is not a full colour. */
export function normalizeHex(raw: string): string | null {
  const digits = /^#?([0-9a-f]{6})$/i.exec(raw.trim())?.[1];
  return digits ? `#${digits.toLowerCase()}` : null;
}

/** Colours hold the text as typed; null is the theme's own. */
export const AppearanceSchema = z
  .object({
    base: z.enum(['default', ...base.options]),
    primary: z.string().nullable(),
    accent: z.string().nullable(),
    background_tint: z.string().nullable(),
    radius,
    heading_font,
  })
  .superRefine((values, ctx) => {
    if (values.base === 'default') return;
    for (const name of COLOR_FIELDS) {
      const raw = values[name];
      if (raw !== null && normalizeHex(raw) === null)
        ctx.addIssue({ code: 'custom', path: [name], message: COLOR_MESSAGE });
    }
  });
export type AppearanceValues = z.infer<typeof AppearanceSchema>;

export const SITE_DEFAULT_VALUES: AppearanceValues = {
  base: 'default',
  primary: null,
  accent: null,
  background_tint: null,
  radius: null,
  heading_font: null,
};

export const toFormValues = (theme: OrgThemeConfig | null): AppearanceValues =>
  theme ? { ...theme } : { ...SITE_DEFAULT_VALUES };

/** What to save; null means no organization theme. */
export function toUpdate(values: AppearanceValues): OrgThemeUpdate | null {
  if (values.base === 'default') return null;
  const color = (raw: string | null) => raw && normalizeHex(raw);
  return {
    base: values.base,
    primary: color(values.primary),
    accent: color(values.accent),
    background_tint: color(values.background_tint),
    radius: values.radius,
    heading_font: values.heading_font,
  };
}

/** `values`, with each unusable colour replaced by the one in `previous`. */
export function keepValid(
  values: AppearanceValues,
  previous: AppearanceValues,
): AppearanceValues {
  const next = { ...values };
  for (const name of COLOR_FIELDS) {
    const raw = values[name];
    if (raw !== null) next[name] = normalizeHex(raw) ?? previous[name];
  }
  return next;
}
