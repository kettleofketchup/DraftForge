// GENERATED FILE - DO NOT EDIT.
// Source: backend/draft/catalogs/schemas.py
// Regenerate with: just py::gen-herodraft-config
import { z } from 'zod';

export const BlockerSchema = z.object({
  game_type: z.number().int(),
  code: z.string().regex(new RegExp('^[a-z][a-z0-9_]*$')),
  detail: z.string().min(1).max(2048),
  kind: z.enum(['release', 'coverage']),
});
export type Blocker = z.infer<typeof BlockerSchema>;

export const ConfigurationReadErrorSchema = z.object({
  code: z.string().regex(new RegExp('^[a-z][a-z0-9_]*$')),
  detail: z.string().min(1).max(2048),
});
export type ConfigurationReadError = z.infer<
  typeof ConfigurationReadErrorSchema
>;

export const ConfigurationStatusSchema = z.object({
  state: z.enum(['unconfigured', 'current', 'superseded', 'stale', 'invalid']),
  resolved_preset_version: z.union([
    z.string().regex(new RegExp('^[1-9][0-9]*(?:\\.[0-9]+)*$')).max(64),
    z.null(),
  ]),
  code: z.union([z.string().min(1).max(2048), z.null()]),
});
export type ConfigurationStatus = z.infer<typeof ConfigurationStatusSchema>;

export const HeroRecordSchema = z.object({
  id: z.number().int().gte(1).lte(32767),
  slug: z.string().regex(new RegExp('^[a-z0-9_][a-z0-9_-]*$')).min(1).max(128),
  name: z.string().min(1).max(2048),
});
export type HeroRecord = z.infer<typeof HeroRecordSchema>;

export const CatalogRecordSchema = z.object({
  key: z.string().regex(new RegExp('^[a-z0-9][a-z0-9-]*$')).min(1).max(128),
  version: z.string().regex(new RegExp('^[1-9][0-9]*(?:\\.[0-9]+)*$')).max(64),
  game_type: z.number().int().gte(1).lte(2),
  digest: z.string().regex(new RegExp('^[0-9a-f]{64}$')),
  build: z.string().min(1).max(2048),
  source_url: z.string().min(1).max(2048),
  retrieved_at: z.string().min(1).max(2048),
  source_digest: z.string().regex(new RegExp('^[0-9a-f]{64}$')),
  eligibility_policy: z.string().min(1).max(2048),
  data_terms: z.string().min(1).max(2048),
  asset_terms: z.string().min(1).max(2048),
  catalog_verified: z.boolean(),
  eligibility_verified: z.boolean(),
  terms_verified: z.boolean(),
  heroes: z.array(HeroRecordSchema).min(1).max(1024),
});
export type CatalogRecord = z.infer<typeof CatalogRecordSchema>;

export const PresetSelectionSchema = z
  .object({
    schema_version: z.literal(1),
    preset_key: z
      .string()
      .regex(new RegExp('^[a-z0-9][a-z0-9-]*$'))
      .min(1)
      .max(128),
    preset_version: z
      .string()
      .regex(new RegExp('^[1-9][0-9]*(?:\\.[0-9]+)*$'))
      .max(64),
  })
  .strict();
export type PresetSelection = z.infer<typeof PresetSelectionSchema>;

export const PresetSequenceSourceSchema = z.object({
  kind: z.literal('preset'),
  key: z.string().regex(new RegExp('^[a-z0-9][a-z0-9-]*$')).min(1).max(128),
  version: z.string().regex(new RegExp('^[1-9][0-9]*(?:\\.[0-9]+)*$')).max(64),
});
export type PresetSequenceSource = z.infer<typeof PresetSequenceSourceSchema>;

export const ProvenanceRecordSchema = z.object({
  id: z.string().regex(new RegExp('^[a-z0-9][a-z0-9-]*$')).min(1).max(128),
  order_key: z
    .string()
    .regex(new RegExp('^[a-z0-9][a-z0-9-]*$'))
    .min(1)
    .max(128),
  order_version: z
    .string()
    .regex(new RegExp('^[1-9][0-9]*(?:\\.[0-9]+)*$'))
    .max(64),
  competition: z.string().min(1).max(2048),
  season: z.string().min(1).max(2048),
  stage: z.string().min(1).max(2048),
  rulebook_version: z.string().min(1).max(2048),
  source_url: z.string().min(1).max(2048),
  section: z.string().min(1).max(2048),
  retrieved_at: z.string().min(1).max(2048),
  source_digest: z.union([
    z.string().regex(new RegExp('^[0-9a-f]{64}$')),
    z.null(),
  ]),
  limitations: z.array(z.string().min(1).max(2048)).min(1).max(32),
  verified: z.boolean(),
});
export type ProvenanceRecord = z.infer<typeof ProvenanceRecordSchema>;

export const SequenceStepSchema = z.object({
  team: z.enum(['first', 'second']),
  action: z.enum(['pick', 'ban']),
});
export type SequenceStep = z.infer<typeof SequenceStepSchema>;

export const DraftConfigurationSchema = z.object({
  schema_version: z.literal(1),
  game_type: z.number().int().gte(1).lte(2),
  catalog_key: z
    .string()
    .regex(new RegExp('^[a-z0-9][a-z0-9-]*$'))
    .min(1)
    .max(128),
  catalog_version: z
    .string()
    .regex(new RegExp('^[1-9][0-9]*(?:\\.[0-9]+)*$'))
    .max(64),
  catalog_digest: z.string().regex(new RegExp('^[0-9a-f]{64}$')),
  pool_digest: z.string().regex(new RegExp('^[0-9a-f]{64}$')),
  eligible_hero_ids: z
    .array(z.number().int().gte(1).lte(32767))
    .min(1)
    .max(1024),
  sequence_source: z.discriminatedUnion('kind', [PresetSequenceSourceSchema]),
  sequence_digest: z.string().regex(new RegExp('^[0-9a-f]{64}$')),
  team_size: z.number().int().gte(1).lte(64),
  sequence: z.array(SequenceStepSchema).min(1).max(128),
  provenance_ids: z
    .array(z.string().regex(new RegExp('^[a-z0-9][a-z0-9-]*$')).min(1).max(128))
    .min(1)
    .max(64),
  side_labels: z.array(z.string().min(1).max(2048)).min(2).max(2),
});
export type DraftConfiguration = z.infer<typeof DraftConfigurationSchema>;

export const SupportedPresetSchema = z.object({
  key: z.string().regex(new RegExp('^[a-z0-9][a-z0-9-]*$')).min(1).max(128),
  version: z.string().regex(new RegExp('^[1-9][0-9]*(?:\\.[0-9]+)*$')).max(64),
  catalog_key: z
    .string()
    .regex(new RegExp('^[a-z0-9][a-z0-9-]*$'))
    .min(1)
    .max(128),
  catalog_version: z
    .string()
    .regex(new RegExp('^[1-9][0-9]*(?:\\.[0-9]+)*$'))
    .max(64),
  sequence_digest: z.string().regex(new RegExp('^[0-9a-f]{64}$')),
  team_size: z.number().int().gte(1).lte(64),
  action_count: z.number().int().gte(1).lte(128),
  provenance: z.array(ProvenanceRecordSchema),
  side_labels: z.array(z.string().min(1).max(2048)).min(2).max(2),
  eligible_count: z.number().int().gte(1).lte(1024),
  eligibility_mode: z.literal('current_pool'),
});
export type SupportedPreset = z.infer<typeof SupportedPresetSchema>;

export const SupportedOptionsSchema = z.object({
  schema_version: z.literal(1),
  game_type: z.number().int(),
  availability: z.enum(['supported', 'unavailable']),
  blockers: z.array(BlockerSchema),
  catalogs: z.array(CatalogRecordSchema),
  presets: z.array(SupportedPresetSchema),
  current_default: z.union([PresetSelectionSchema, z.null()]),
});
export type SupportedOptions = z.infer<typeof SupportedOptionsSchema>;

export const HeroDraftConfigurationApiSchema = z
  .object({
    draft_config: DraftConfigurationSchema,
    configuration_error: z.union([ConfigurationReadErrorSchema, z.null()]),
    selection: PresetSelectionSchema,
    status: ConfigurationStatusSchema,
    options: SupportedOptionsSchema,
  })
  .describe('Generated wire contract root; never instantiated.');
export type HeroDraftConfigurationApi = z.infer<
  typeof HeroDraftConfigurationApiSchema
>;
