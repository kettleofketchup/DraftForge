// GENERATED FILE - DO NOT EDIT.
// Source: backend/orgsites/api_schemas.py
// Regenerate with: just py::gen-org-site-api
import { z } from 'zod';

export const HeldLabelSchema = z.object({
  label: z.string(),
  until: z.string().datetime({ offset: true }),
});
export type HeldLabel = z.infer<typeof HeldLabelSchema>;

export const SubdomainSettingsSchema = z.object({
  enabled: z.boolean(),
  base_domain: z.string(),
  label: z.union([z.string(), z.null()]),
  url: z.union([z.string(), z.null()]),
  held: z.array(HeldLabelSchema),
});
export type SubdomainSettings = z.infer<typeof SubdomainSettingsSchema>;

export const OrgSiteApiSchema = z
  .object({ subdomain: SubdomainSettingsSchema })
  .describe("Export root: its nested models become the frontend's schemas.");
export type OrgSiteApi = z.infer<typeof OrgSiteApiSchema>;
