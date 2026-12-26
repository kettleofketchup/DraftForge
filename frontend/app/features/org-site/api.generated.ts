// GENERATED FILE - DO NOT EDIT.
// Source: backend/orgsites/api_schemas.py
// Regenerate with: just py::gen-org-site-api
import { z } from 'zod';

export const HeldLabelSchema = z.object({
  label: z.string(),
  until: z.string().datetime({ offset: true }),
});
export type HeldLabel = z.infer<typeof HeldLabelSchema>;

export const SiteOrganizationSchema = z.object({
  pk: z.number().int(),
  name: z.string(),
  logo: z.string(),
  description: z.string(),
  members_private: z.boolean(),
});
export type SiteOrganization = z.infer<typeof SiteOrganizationSchema>;

export const SiteViewerSchema = z.object({ can_view_members: z.boolean() });
export type SiteViewer = z.infer<typeof SiteViewerSchema>;

export const SiteContextSchema = z.object({
  kind: z.enum(['canonical', 'org', 'dead']),
  label: z.union([z.string(), z.null()]),
  organization: z.union([SiteOrganizationSchema, z.null()]),
  canonical_url: z.string(),
  replacement_url: z.union([z.string(), z.null()]),
  viewer: SiteViewerSchema,
});
export type SiteContext = z.infer<typeof SiteContextSchema>;

export const SubdomainSettingsSchema = z.object({
  enabled: z.boolean(),
  base_domain: z.string(),
  label: z.union([z.string(), z.null()]),
  url: z.union([z.string(), z.null()]),
  held: z.array(HeldLabelSchema),
});
export type SubdomainSettings = z.infer<typeof SubdomainSettingsSchema>;

export const OrgSiteApiSchema = z
  .object({ subdomain: SubdomainSettingsSchema, site: SiteContextSchema })
  .describe("Export root: its nested models become the frontend's schemas.");
export type OrgSiteApi = z.infer<typeof OrgSiteApiSchema>;
