// GENERATED FILE - DO NOT EDIT.
// Source: backend/org/theme/schemas.py
// Regenerate with: just py::gen-org-theme-api
import { z } from 'zod';

export const OrgThemeConfigSchema = z.object({
  base: z.enum(['neon', 'slate', 'aegis', 'tidal']),
  primary: z.union([
    z.string().regex(new RegExp('^#[0-9a-fA-F]{6}$')),
    z.null(),
  ]),
  accent: z.union([
    z.string().regex(new RegExp('^#[0-9a-fA-F]{6}$')),
    z.null(),
  ]),
  background_tint: z.union([
    z.string().regex(new RegExp('^#[0-9a-fA-F]{6}$')),
    z.null(),
  ]),
  radius: z.union([
    z.enum(['square', 'small', 'medium', 'large', 'round']),
    z.null(),
  ]),
  heading_font: z.union([
    z.enum(['system', 'inter', 'sofia-sans-extra-condensed', 'nunito']),
    z.null(),
  ]),
});
export type OrgThemeConfig = z.infer<typeof OrgThemeConfigSchema>;

export const OrgThemeResponseSchema = z.object({
  organization_pk: z.number().int(),
  theme: z.union([OrgThemeConfigSchema, z.null()]),
});
export type OrgThemeResponse = z.infer<typeof OrgThemeResponseSchema>;

export const OrgThemeUpdateSchema = z
  .object({
    base: z.enum(['neon', 'slate', 'aegis', 'tidal']),
    primary: z.union([
      z.string().regex(new RegExp('^#[0-9a-fA-F]{6}$')),
      z.null(),
    ]),
    accent: z.union([
      z.string().regex(new RegExp('^#[0-9a-fA-F]{6}$')),
      z.null(),
    ]),
    background_tint: z.union([
      z.string().regex(new RegExp('^#[0-9a-fA-F]{6}$')),
      z.null(),
    ]),
    radius: z.union([
      z.enum(['square', 'small', 'medium', 'large', 'round']),
      z.null(),
    ]),
    heading_font: z.union([
      z.enum(['system', 'inter', 'sofia-sans-extra-condensed', 'nunito']),
      z.null(),
    ]),
  })
  .strict();
export type OrgThemeUpdate = z.infer<typeof OrgThemeUpdateSchema>;

export const OrgThemeApiSchema = z.object({
  update: OrgThemeUpdateSchema,
  response: OrgThemeResponseSchema,
});
export type OrgThemeApi = z.infer<typeof OrgThemeApiSchema>;
