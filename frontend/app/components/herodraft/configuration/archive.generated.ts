// GENERATED FILE - DO NOT EDIT.
// Source: backend/draft/catalogs/data/
// Regenerate with: just py::gen-herodraft-archive
import { z } from 'zod';

export const HeroRecordSchema = z
  .object({
    id: z.number().int().gte(1).lte(32767),
    slug: z
      .string()
      .regex(new RegExp('^[a-z0-9_][a-z0-9_-]*$'))
      .min(1)
      .max(128),
    name: z.string().min(1).max(2048),
  })
  .strict();
export type HeroRecord = z.infer<typeof HeroRecordSchema>;

export const CatalogRecordSchema = z
  .object({
    key: z.string().regex(new RegExp('^[a-z0-9][a-z0-9-]*$')).min(1).max(128),
    version: z
      .string()
      .regex(new RegExp('^[1-9][0-9]*(?:\\.[0-9]+)*$'))
      .max(64),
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
  })
  .strict();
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

export const PresetSequenceSourceSchema = z
  .object({
    kind: z.literal('preset'),
    key: z.string().regex(new RegExp('^[a-z0-9][a-z0-9-]*$')).min(1).max(128),
    version: z
      .string()
      .regex(new RegExp('^[1-9][0-9]*(?:\\.[0-9]+)*$'))
      .max(64),
  })
  .strict();
export type PresetSequenceSource = z.infer<typeof PresetSequenceSourceSchema>;

export const SequenceStepSchema = z
  .object({
    team: z.enum(['first', 'second']),
    action: z.enum(['pick', 'ban']),
  })
  .strict();
export type SequenceStep = z.infer<typeof SequenceStepSchema>;

export const DraftConfigurationSchema = z
  .object({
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
      .array(
        z.string().regex(new RegExp('^[a-z0-9][a-z0-9-]*$')).min(1).max(128),
      )
      .min(1)
      .max(64),
    side_labels: z.array(z.string().min(1).max(2048)).min(2).max(2),
  })
  .strict();
export type DraftConfiguration = z.infer<typeof DraftConfigurationSchema>;

export const ArchiveGameSchema = z
  .object({
    game_type: z.number().int().gte(1).lte(2),
    current_default: z.union([PresetSelectionSchema, z.null()]),
    catalogs: z.array(CatalogRecordSchema).min(1),
    configurations: z.array(DraftConfigurationSchema),
  })
  .strict();
export type ArchiveGame = z.infer<typeof ArchiveGameSchema>;

export const ShippedArchiveSchema = z
  .object({
    schema_version: z.literal(1),
    games: z.array(ArchiveGameSchema).min(1),
  })
  .strict();
export type ShippedArchive = z.infer<typeof ShippedArchiveSchema>;

export const SHIPPED_ARCHIVE: ShippedArchive = {
  schema_version: 1,
  games: [
    {
      game_type: 1,
      current_default: {
        schema_version: 1,
        preset_key: 'dota-captains',
        preset_version: '2',
      },
      catalogs: [
        {
          key: 'dota',
          version: '1',
          game_type: 1,
          digest:
            '7259f028daaa3aaefa7c12eda2a6b2ab759188d7c9c89eb4939266c191c68f99',
          build:
            'dotaconstants 10.7.0; DraftForge DOTA_RULES b5b843a987e1694d3a67cae01cbba4e3bc20c67e',
          source_url:
            'https://registry.npmjs.org/dotaconstants/-/dotaconstants-10.7.0.tgz',
          retrieved_at: '2026-12-01',
          source_digest:
            'a975b2272938b732b27a7c53c526bfcdf8377d68859457cd33b47a4d993bbb3a',
          eligibility_policy:
            'Compatibility baseline: all 127 IDs in shipped DOTA_RULES, not a reconstruction of a historical tournament pool.',
          data_terms:
            'Existing dotaconstants 10.7.0 metadata dependency declares MIT; Valve game-data rights are not independently granted by that declaration.',
          asset_terms:
            'No images included in this catalog. Existing Dota presentation is unchanged; no new artwork permission is asserted.',
          catalog_verified: true,
          eligibility_verified: true,
          terms_verified: true,
          heroes: [
            { id: 1, slug: 'npc_dota_hero_antimage', name: 'Anti-Mage' },
            { id: 2, slug: 'npc_dota_hero_axe', name: 'Axe' },
            { id: 3, slug: 'npc_dota_hero_bane', name: 'Bane' },
            { id: 4, slug: 'npc_dota_hero_bloodseeker', name: 'Bloodseeker' },
            {
              id: 5,
              slug: 'npc_dota_hero_crystal_maiden',
              name: 'Crystal Maiden',
            },
            { id: 6, slug: 'npc_dota_hero_drow_ranger', name: 'Drow Ranger' },
            { id: 7, slug: 'npc_dota_hero_earthshaker', name: 'Earthshaker' },
            { id: 8, slug: 'npc_dota_hero_juggernaut', name: 'Juggernaut' },
            { id: 9, slug: 'npc_dota_hero_mirana', name: 'Mirana' },
            { id: 10, slug: 'npc_dota_hero_morphling', name: 'Morphling' },
            { id: 11, slug: 'npc_dota_hero_nevermore', name: 'Shadow Fiend' },
            {
              id: 12,
              slug: 'npc_dota_hero_phantom_lancer',
              name: 'Phantom Lancer',
            },
            { id: 13, slug: 'npc_dota_hero_puck', name: 'Puck' },
            { id: 14, slug: 'npc_dota_hero_pudge', name: 'Pudge' },
            { id: 15, slug: 'npc_dota_hero_razor', name: 'Razor' },
            { id: 16, slug: 'npc_dota_hero_sand_king', name: 'Sand King' },
            {
              id: 17,
              slug: 'npc_dota_hero_storm_spirit',
              name: 'Storm Spirit',
            },
            { id: 18, slug: 'npc_dota_hero_sven', name: 'Sven' },
            { id: 19, slug: 'npc_dota_hero_tiny', name: 'Tiny' },
            {
              id: 20,
              slug: 'npc_dota_hero_vengefulspirit',
              name: 'Vengeful Spirit',
            },
            { id: 21, slug: 'npc_dota_hero_windrunner', name: 'Windranger' },
            { id: 22, slug: 'npc_dota_hero_zuus', name: 'Zeus' },
            { id: 23, slug: 'npc_dota_hero_kunkka', name: 'Kunkka' },
            { id: 25, slug: 'npc_dota_hero_lina', name: 'Lina' },
            { id: 26, slug: 'npc_dota_hero_lion', name: 'Lion' },
            {
              id: 27,
              slug: 'npc_dota_hero_shadow_shaman',
              name: 'Shadow Shaman',
            },
            { id: 28, slug: 'npc_dota_hero_slardar', name: 'Slardar' },
            { id: 29, slug: 'npc_dota_hero_tidehunter', name: 'Tidehunter' },
            {
              id: 30,
              slug: 'npc_dota_hero_witch_doctor',
              name: 'Witch Doctor',
            },
            { id: 31, slug: 'npc_dota_hero_lich', name: 'Lich' },
            { id: 32, slug: 'npc_dota_hero_riki', name: 'Riki' },
            { id: 33, slug: 'npc_dota_hero_enigma', name: 'Enigma' },
            { id: 34, slug: 'npc_dota_hero_tinker', name: 'Tinker' },
            { id: 35, slug: 'npc_dota_hero_sniper', name: 'Sniper' },
            { id: 36, slug: 'npc_dota_hero_necrolyte', name: 'Necrophos' },
            { id: 37, slug: 'npc_dota_hero_warlock', name: 'Warlock' },
            { id: 38, slug: 'npc_dota_hero_beastmaster', name: 'Beastmaster' },
            {
              id: 39,
              slug: 'npc_dota_hero_queenofpain',
              name: 'Queen of Pain',
            },
            { id: 40, slug: 'npc_dota_hero_venomancer', name: 'Venomancer' },
            {
              id: 41,
              slug: 'npc_dota_hero_faceless_void',
              name: 'Faceless Void',
            },
            {
              id: 42,
              slug: 'npc_dota_hero_skeleton_king',
              name: 'Wraith King',
            },
            {
              id: 43,
              slug: 'npc_dota_hero_death_prophet',
              name: 'Death Prophet',
            },
            {
              id: 44,
              slug: 'npc_dota_hero_phantom_assassin',
              name: 'Phantom Assassin',
            },
            { id: 45, slug: 'npc_dota_hero_pugna', name: 'Pugna' },
            {
              id: 46,
              slug: 'npc_dota_hero_templar_assassin',
              name: 'Templar Assassin',
            },
            { id: 47, slug: 'npc_dota_hero_viper', name: 'Viper' },
            { id: 48, slug: 'npc_dota_hero_luna', name: 'Luna' },
            {
              id: 49,
              slug: 'npc_dota_hero_dragon_knight',
              name: 'Dragon Knight',
            },
            { id: 50, slug: 'npc_dota_hero_dazzle', name: 'Dazzle' },
            { id: 51, slug: 'npc_dota_hero_rattletrap', name: 'Clockwerk' },
            { id: 52, slug: 'npc_dota_hero_leshrac', name: 'Leshrac' },
            { id: 53, slug: 'npc_dota_hero_furion', name: "Nature's Prophet" },
            { id: 54, slug: 'npc_dota_hero_life_stealer', name: 'Lifestealer' },
            { id: 55, slug: 'npc_dota_hero_dark_seer', name: 'Dark Seer' },
            { id: 56, slug: 'npc_dota_hero_clinkz', name: 'Clinkz' },
            { id: 57, slug: 'npc_dota_hero_omniknight', name: 'Omniknight' },
            { id: 58, slug: 'npc_dota_hero_enchantress', name: 'Enchantress' },
            { id: 59, slug: 'npc_dota_hero_huskar', name: 'Huskar' },
            {
              id: 60,
              slug: 'npc_dota_hero_night_stalker',
              name: 'Night Stalker',
            },
            { id: 61, slug: 'npc_dota_hero_broodmother', name: 'Broodmother' },
            {
              id: 62,
              slug: 'npc_dota_hero_bounty_hunter',
              name: 'Bounty Hunter',
            },
            { id: 63, slug: 'npc_dota_hero_weaver', name: 'Weaver' },
            { id: 64, slug: 'npc_dota_hero_jakiro', name: 'Jakiro' },
            { id: 65, slug: 'npc_dota_hero_batrider', name: 'Batrider' },
            { id: 66, slug: 'npc_dota_hero_chen', name: 'Chen' },
            { id: 67, slug: 'npc_dota_hero_spectre', name: 'Spectre' },
            {
              id: 68,
              slug: 'npc_dota_hero_ancient_apparition',
              name: 'Ancient Apparition',
            },
            { id: 69, slug: 'npc_dota_hero_doom_bringer', name: 'Doom' },
            { id: 70, slug: 'npc_dota_hero_ursa', name: 'Ursa' },
            {
              id: 71,
              slug: 'npc_dota_hero_spirit_breaker',
              name: 'Spirit Breaker',
            },
            { id: 72, slug: 'npc_dota_hero_gyrocopter', name: 'Gyrocopter' },
            { id: 73, slug: 'npc_dota_hero_alchemist', name: 'Alchemist' },
            { id: 74, slug: 'npc_dota_hero_invoker', name: 'Invoker' },
            { id: 75, slug: 'npc_dota_hero_silencer', name: 'Silencer' },
            {
              id: 76,
              slug: 'npc_dota_hero_obsidian_destroyer',
              name: 'Outworld Devourer',
            },
            { id: 77, slug: 'npc_dota_hero_lycan', name: 'Lycan' },
            { id: 78, slug: 'npc_dota_hero_brewmaster', name: 'Brewmaster' },
            {
              id: 79,
              slug: 'npc_dota_hero_shadow_demon',
              name: 'Shadow Demon',
            },
            { id: 80, slug: 'npc_dota_hero_lone_druid', name: 'Lone Druid' },
            {
              id: 81,
              slug: 'npc_dota_hero_chaos_knight',
              name: 'Chaos Knight',
            },
            { id: 82, slug: 'npc_dota_hero_meepo', name: 'Meepo' },
            { id: 83, slug: 'npc_dota_hero_treant', name: 'Treant Protector' },
            { id: 84, slug: 'npc_dota_hero_ogre_magi', name: 'Ogre Magi' },
            { id: 85, slug: 'npc_dota_hero_undying', name: 'Undying' },
            { id: 86, slug: 'npc_dota_hero_rubick', name: 'Rubick' },
            { id: 87, slug: 'npc_dota_hero_disruptor', name: 'Disruptor' },
            {
              id: 88,
              slug: 'npc_dota_hero_nyx_assassin',
              name: 'Nyx Assassin',
            },
            { id: 89, slug: 'npc_dota_hero_naga_siren', name: 'Naga Siren' },
            {
              id: 90,
              slug: 'npc_dota_hero_keeper_of_the_light',
              name: 'Keeper of the Light',
            },
            { id: 91, slug: 'npc_dota_hero_wisp', name: 'Io' },
            { id: 92, slug: 'npc_dota_hero_visage', name: 'Visage' },
            { id: 93, slug: 'npc_dota_hero_slark', name: 'Slark' },
            { id: 94, slug: 'npc_dota_hero_medusa', name: 'Medusa' },
            {
              id: 95,
              slug: 'npc_dota_hero_troll_warlord',
              name: 'Troll Warlord',
            },
            {
              id: 96,
              slug: 'npc_dota_hero_centaur',
              name: 'Centaur Warrunner',
            },
            { id: 97, slug: 'npc_dota_hero_magnataur', name: 'Magnus' },
            { id: 98, slug: 'npc_dota_hero_shredder', name: 'Timbersaw' },
            { id: 99, slug: 'npc_dota_hero_bristleback', name: 'Bristleback' },
            { id: 100, slug: 'npc_dota_hero_tusk', name: 'Tusk' },
            {
              id: 101,
              slug: 'npc_dota_hero_skywrath_mage',
              name: 'Skywrath Mage',
            },
            { id: 102, slug: 'npc_dota_hero_abaddon', name: 'Abaddon' },
            { id: 103, slug: 'npc_dota_hero_elder_titan', name: 'Elder Titan' },
            {
              id: 104,
              slug: 'npc_dota_hero_legion_commander',
              name: 'Legion Commander',
            },
            { id: 105, slug: 'npc_dota_hero_techies', name: 'Techies' },
            {
              id: 106,
              slug: 'npc_dota_hero_ember_spirit',
              name: 'Ember Spirit',
            },
            {
              id: 107,
              slug: 'npc_dota_hero_earth_spirit',
              name: 'Earth Spirit',
            },
            {
              id: 108,
              slug: 'npc_dota_hero_abyssal_underlord',
              name: 'Underlord',
            },
            { id: 109, slug: 'npc_dota_hero_terrorblade', name: 'Terrorblade' },
            { id: 110, slug: 'npc_dota_hero_phoenix', name: 'Phoenix' },
            { id: 111, slug: 'npc_dota_hero_oracle', name: 'Oracle' },
            {
              id: 112,
              slug: 'npc_dota_hero_winter_wyvern',
              name: 'Winter Wyvern',
            },
            { id: 113, slug: 'npc_dota_hero_arc_warden', name: 'Arc Warden' },
            { id: 114, slug: 'npc_dota_hero_monkey_king', name: 'Monkey King' },
            { id: 119, slug: 'npc_dota_hero_dark_willow', name: 'Dark Willow' },
            { id: 120, slug: 'npc_dota_hero_pangolier', name: 'Pangolier' },
            { id: 121, slug: 'npc_dota_hero_grimstroke', name: 'Grimstroke' },
            { id: 123, slug: 'npc_dota_hero_hoodwink', name: 'Hoodwink' },
            { id: 126, slug: 'npc_dota_hero_void_spirit', name: 'Void Spirit' },
            { id: 128, slug: 'npc_dota_hero_snapfire', name: 'Snapfire' },
            { id: 129, slug: 'npc_dota_hero_mars', name: 'Mars' },
            { id: 131, slug: 'npc_dota_hero_ringmaster', name: 'Ring Master' },
            { id: 135, slug: 'npc_dota_hero_dawnbreaker', name: 'Dawnbreaker' },
            { id: 136, slug: 'npc_dota_hero_marci', name: 'Marci' },
            {
              id: 137,
              slug: 'npc_dota_hero_primal_beast',
              name: 'Primal Beast',
            },
            { id: 138, slug: 'npc_dota_hero_muerta', name: 'Muerta' },
            { id: 145, slug: 'npc_dota_hero_kez', name: 'Kez' },
            { id: 155, slug: 'npc_dota_hero_largo', name: 'Largo' },
          ],
        },
        {
          key: 'dota',
          version: '2',
          game_type: 1,
          digest:
            '4975aed31bf59108275c69cc6db23ce911d1bf98271772284592e92970f9f64f',
          build: 'dotaconstants 10.10.0; dota@1 pool plus Bex (150)',
          source_url:
            'https://registry.npmjs.org/dotaconstants/-/dotaconstants-10.10.0.tgz',
          retrieved_at: '2026-12-10',
          source_digest:
            '451402e4546b87f25e29f9262a3022435392add7b34e219c01facc7771865ce6',
          eligibility_policy:
            'All 128 IDs: the dota@1 compatibility baseline plus Bex (150), added in dotaconstants 10.10.0.',
          data_terms:
            'dotaconstants 10.10.0 metadata dependency declares MIT; Valve game-data rights are not independently granted by that declaration.',
          asset_terms:
            'No images included in this catalog. Existing Dota presentation is unchanged; no new artwork permission is asserted.',
          catalog_verified: true,
          eligibility_verified: true,
          terms_verified: true,
          heroes: [
            { id: 1, slug: 'npc_dota_hero_antimage', name: 'Anti-Mage' },
            { id: 2, slug: 'npc_dota_hero_axe', name: 'Axe' },
            { id: 3, slug: 'npc_dota_hero_bane', name: 'Bane' },
            { id: 4, slug: 'npc_dota_hero_bloodseeker', name: 'Bloodseeker' },
            {
              id: 5,
              slug: 'npc_dota_hero_crystal_maiden',
              name: 'Crystal Maiden',
            },
            { id: 6, slug: 'npc_dota_hero_drow_ranger', name: 'Drow Ranger' },
            { id: 7, slug: 'npc_dota_hero_earthshaker', name: 'Earthshaker' },
            { id: 8, slug: 'npc_dota_hero_juggernaut', name: 'Juggernaut' },
            { id: 9, slug: 'npc_dota_hero_mirana', name: 'Mirana' },
            { id: 10, slug: 'npc_dota_hero_morphling', name: 'Morphling' },
            { id: 11, slug: 'npc_dota_hero_nevermore', name: 'Shadow Fiend' },
            {
              id: 12,
              slug: 'npc_dota_hero_phantom_lancer',
              name: 'Phantom Lancer',
            },
            { id: 13, slug: 'npc_dota_hero_puck', name: 'Puck' },
            { id: 14, slug: 'npc_dota_hero_pudge', name: 'Pudge' },
            { id: 15, slug: 'npc_dota_hero_razor', name: 'Razor' },
            { id: 16, slug: 'npc_dota_hero_sand_king', name: 'Sand King' },
            {
              id: 17,
              slug: 'npc_dota_hero_storm_spirit',
              name: 'Storm Spirit',
            },
            { id: 18, slug: 'npc_dota_hero_sven', name: 'Sven' },
            { id: 19, slug: 'npc_dota_hero_tiny', name: 'Tiny' },
            {
              id: 20,
              slug: 'npc_dota_hero_vengefulspirit',
              name: 'Vengeful Spirit',
            },
            { id: 21, slug: 'npc_dota_hero_windrunner', name: 'Windranger' },
            { id: 22, slug: 'npc_dota_hero_zuus', name: 'Zeus' },
            { id: 23, slug: 'npc_dota_hero_kunkka', name: 'Kunkka' },
            { id: 25, slug: 'npc_dota_hero_lina', name: 'Lina' },
            { id: 26, slug: 'npc_dota_hero_lion', name: 'Lion' },
            {
              id: 27,
              slug: 'npc_dota_hero_shadow_shaman',
              name: 'Shadow Shaman',
            },
            { id: 28, slug: 'npc_dota_hero_slardar', name: 'Slardar' },
            { id: 29, slug: 'npc_dota_hero_tidehunter', name: 'Tidehunter' },
            {
              id: 30,
              slug: 'npc_dota_hero_witch_doctor',
              name: 'Witch Doctor',
            },
            { id: 31, slug: 'npc_dota_hero_lich', name: 'Lich' },
            { id: 32, slug: 'npc_dota_hero_riki', name: 'Riki' },
            { id: 33, slug: 'npc_dota_hero_enigma', name: 'Enigma' },
            { id: 34, slug: 'npc_dota_hero_tinker', name: 'Tinker' },
            { id: 35, slug: 'npc_dota_hero_sniper', name: 'Sniper' },
            { id: 36, slug: 'npc_dota_hero_necrolyte', name: 'Necrophos' },
            { id: 37, slug: 'npc_dota_hero_warlock', name: 'Warlock' },
            { id: 38, slug: 'npc_dota_hero_beastmaster', name: 'Beastmaster' },
            {
              id: 39,
              slug: 'npc_dota_hero_queenofpain',
              name: 'Queen of Pain',
            },
            { id: 40, slug: 'npc_dota_hero_venomancer', name: 'Venomancer' },
            {
              id: 41,
              slug: 'npc_dota_hero_faceless_void',
              name: 'Faceless Void',
            },
            {
              id: 42,
              slug: 'npc_dota_hero_skeleton_king',
              name: 'Wraith King',
            },
            {
              id: 43,
              slug: 'npc_dota_hero_death_prophet',
              name: 'Death Prophet',
            },
            {
              id: 44,
              slug: 'npc_dota_hero_phantom_assassin',
              name: 'Phantom Assassin',
            },
            { id: 45, slug: 'npc_dota_hero_pugna', name: 'Pugna' },
            {
              id: 46,
              slug: 'npc_dota_hero_templar_assassin',
              name: 'Templar Assassin',
            },
            { id: 47, slug: 'npc_dota_hero_viper', name: 'Viper' },
            { id: 48, slug: 'npc_dota_hero_luna', name: 'Luna' },
            {
              id: 49,
              slug: 'npc_dota_hero_dragon_knight',
              name: 'Dragon Knight',
            },
            { id: 50, slug: 'npc_dota_hero_dazzle', name: 'Dazzle' },
            { id: 51, slug: 'npc_dota_hero_rattletrap', name: 'Clockwerk' },
            { id: 52, slug: 'npc_dota_hero_leshrac', name: 'Leshrac' },
            { id: 53, slug: 'npc_dota_hero_furion', name: "Nature's Prophet" },
            { id: 54, slug: 'npc_dota_hero_life_stealer', name: 'Lifestealer' },
            { id: 55, slug: 'npc_dota_hero_dark_seer', name: 'Dark Seer' },
            { id: 56, slug: 'npc_dota_hero_clinkz', name: 'Clinkz' },
            { id: 57, slug: 'npc_dota_hero_omniknight', name: 'Omniknight' },
            { id: 58, slug: 'npc_dota_hero_enchantress', name: 'Enchantress' },
            { id: 59, slug: 'npc_dota_hero_huskar', name: 'Huskar' },
            {
              id: 60,
              slug: 'npc_dota_hero_night_stalker',
              name: 'Night Stalker',
            },
            { id: 61, slug: 'npc_dota_hero_broodmother', name: 'Broodmother' },
            {
              id: 62,
              slug: 'npc_dota_hero_bounty_hunter',
              name: 'Bounty Hunter',
            },
            { id: 63, slug: 'npc_dota_hero_weaver', name: 'Weaver' },
            { id: 64, slug: 'npc_dota_hero_jakiro', name: 'Jakiro' },
            { id: 65, slug: 'npc_dota_hero_batrider', name: 'Batrider' },
            { id: 66, slug: 'npc_dota_hero_chen', name: 'Chen' },
            { id: 67, slug: 'npc_dota_hero_spectre', name: 'Spectre' },
            {
              id: 68,
              slug: 'npc_dota_hero_ancient_apparition',
              name: 'Ancient Apparition',
            },
            { id: 69, slug: 'npc_dota_hero_doom_bringer', name: 'Doom' },
            { id: 70, slug: 'npc_dota_hero_ursa', name: 'Ursa' },
            {
              id: 71,
              slug: 'npc_dota_hero_spirit_breaker',
              name: 'Spirit Breaker',
            },
            { id: 72, slug: 'npc_dota_hero_gyrocopter', name: 'Gyrocopter' },
            { id: 73, slug: 'npc_dota_hero_alchemist', name: 'Alchemist' },
            { id: 74, slug: 'npc_dota_hero_invoker', name: 'Invoker' },
            { id: 75, slug: 'npc_dota_hero_silencer', name: 'Silencer' },
            {
              id: 76,
              slug: 'npc_dota_hero_obsidian_destroyer',
              name: 'Outworld Devourer',
            },
            { id: 77, slug: 'npc_dota_hero_lycan', name: 'Lycan' },
            { id: 78, slug: 'npc_dota_hero_brewmaster', name: 'Brewmaster' },
            {
              id: 79,
              slug: 'npc_dota_hero_shadow_demon',
              name: 'Shadow Demon',
            },
            { id: 80, slug: 'npc_dota_hero_lone_druid', name: 'Lone Druid' },
            {
              id: 81,
              slug: 'npc_dota_hero_chaos_knight',
              name: 'Chaos Knight',
            },
            { id: 82, slug: 'npc_dota_hero_meepo', name: 'Meepo' },
            { id: 83, slug: 'npc_dota_hero_treant', name: 'Treant Protector' },
            { id: 84, slug: 'npc_dota_hero_ogre_magi', name: 'Ogre Magi' },
            { id: 85, slug: 'npc_dota_hero_undying', name: 'Undying' },
            { id: 86, slug: 'npc_dota_hero_rubick', name: 'Rubick' },
            { id: 87, slug: 'npc_dota_hero_disruptor', name: 'Disruptor' },
            {
              id: 88,
              slug: 'npc_dota_hero_nyx_assassin',
              name: 'Nyx Assassin',
            },
            { id: 89, slug: 'npc_dota_hero_naga_siren', name: 'Naga Siren' },
            {
              id: 90,
              slug: 'npc_dota_hero_keeper_of_the_light',
              name: 'Keeper of the Light',
            },
            { id: 91, slug: 'npc_dota_hero_wisp', name: 'Io' },
            { id: 92, slug: 'npc_dota_hero_visage', name: 'Visage' },
            { id: 93, slug: 'npc_dota_hero_slark', name: 'Slark' },
            { id: 94, slug: 'npc_dota_hero_medusa', name: 'Medusa' },
            {
              id: 95,
              slug: 'npc_dota_hero_troll_warlord',
              name: 'Troll Warlord',
            },
            {
              id: 96,
              slug: 'npc_dota_hero_centaur',
              name: 'Centaur Warrunner',
            },
            { id: 97, slug: 'npc_dota_hero_magnataur', name: 'Magnus' },
            { id: 98, slug: 'npc_dota_hero_shredder', name: 'Timbersaw' },
            { id: 99, slug: 'npc_dota_hero_bristleback', name: 'Bristleback' },
            { id: 100, slug: 'npc_dota_hero_tusk', name: 'Tusk' },
            {
              id: 101,
              slug: 'npc_dota_hero_skywrath_mage',
              name: 'Skywrath Mage',
            },
            { id: 102, slug: 'npc_dota_hero_abaddon', name: 'Abaddon' },
            { id: 103, slug: 'npc_dota_hero_elder_titan', name: 'Elder Titan' },
            {
              id: 104,
              slug: 'npc_dota_hero_legion_commander',
              name: 'Legion Commander',
            },
            { id: 105, slug: 'npc_dota_hero_techies', name: 'Techies' },
            {
              id: 106,
              slug: 'npc_dota_hero_ember_spirit',
              name: 'Ember Spirit',
            },
            {
              id: 107,
              slug: 'npc_dota_hero_earth_spirit',
              name: 'Earth Spirit',
            },
            {
              id: 108,
              slug: 'npc_dota_hero_abyssal_underlord',
              name: 'Underlord',
            },
            { id: 109, slug: 'npc_dota_hero_terrorblade', name: 'Terrorblade' },
            { id: 110, slug: 'npc_dota_hero_phoenix', name: 'Phoenix' },
            { id: 111, slug: 'npc_dota_hero_oracle', name: 'Oracle' },
            {
              id: 112,
              slug: 'npc_dota_hero_winter_wyvern',
              name: 'Winter Wyvern',
            },
            { id: 113, slug: 'npc_dota_hero_arc_warden', name: 'Arc Warden' },
            { id: 114, slug: 'npc_dota_hero_monkey_king', name: 'Monkey King' },
            { id: 119, slug: 'npc_dota_hero_dark_willow', name: 'Dark Willow' },
            { id: 120, slug: 'npc_dota_hero_pangolier', name: 'Pangolier' },
            { id: 121, slug: 'npc_dota_hero_grimstroke', name: 'Grimstroke' },
            { id: 123, slug: 'npc_dota_hero_hoodwink', name: 'Hoodwink' },
            { id: 126, slug: 'npc_dota_hero_void_spirit', name: 'Void Spirit' },
            { id: 128, slug: 'npc_dota_hero_snapfire', name: 'Snapfire' },
            { id: 129, slug: 'npc_dota_hero_mars', name: 'Mars' },
            { id: 131, slug: 'npc_dota_hero_ringmaster', name: 'Ring Master' },
            { id: 135, slug: 'npc_dota_hero_dawnbreaker', name: 'Dawnbreaker' },
            { id: 136, slug: 'npc_dota_hero_marci', name: 'Marci' },
            {
              id: 137,
              slug: 'npc_dota_hero_primal_beast',
              name: 'Primal Beast',
            },
            { id: 138, slug: 'npc_dota_hero_muerta', name: 'Muerta' },
            { id: 145, slug: 'npc_dota_hero_kez', name: 'Kez' },
            { id: 150, slug: 'npc_dota_hero_bex', name: 'Bex' },
            { id: 155, slug: 'npc_dota_hero_largo', name: 'Largo' },
          ],
        },
      ],
      configurations: [
        {
          schema_version: 1,
          game_type: 1,
          catalog_key: 'dota',
          catalog_version: '1',
          catalog_digest:
            '7259f028daaa3aaefa7c12eda2a6b2ab759188d7c9c89eb4939266c191c68f99',
          pool_digest:
            'e2d795c4c6da2893b4b2f94f8d789ddf7279d7e1a533934e6ea2b0fbfb5569e5',
          eligible_hero_ids: [
            1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19,
            20, 21, 22, 23, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37,
            38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54,
            55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71,
            72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88,
            89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 101, 102, 103, 104,
            105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 119, 120, 121,
            123, 126, 128, 129, 131, 135, 136, 137, 138, 145, 155,
          ],
          sequence_source: {
            kind: 'preset',
            key: 'dota-captains',
            version: '1',
          },
          sequence_digest:
            '24b2096d12eeea8a06b8e11feeedc09a77295311fdaa95df80d4793f82406891',
          team_size: 5,
          sequence: [
            { team: 'first', action: 'ban' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'ban' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
          ],
          provenance_ids: ['dota-shipped-baseline-v1'],
          side_labels: ['Radiant', 'Dire'],
        },
        {
          schema_version: 1,
          game_type: 1,
          catalog_key: 'dota',
          catalog_version: '2',
          catalog_digest:
            '4975aed31bf59108275c69cc6db23ce911d1bf98271772284592e92970f9f64f',
          pool_digest:
            '1c5cc7e8805d73ae7c48f8a35bc48708a47f18c07346919ab7cceefa287d76c7',
          eligible_hero_ids: [
            1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19,
            20, 21, 22, 23, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37,
            38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54,
            55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71,
            72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88,
            89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 101, 102, 103, 104,
            105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 119, 120, 121,
            123, 126, 128, 129, 131, 135, 136, 137, 138, 145, 150, 155,
          ],
          sequence_source: {
            kind: 'preset',
            key: 'dota-captains',
            version: '2',
          },
          sequence_digest:
            '24b2096d12eeea8a06b8e11feeedc09a77295311fdaa95df80d4793f82406891',
          team_size: 5,
          sequence: [
            { team: 'first', action: 'ban' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'ban' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
          ],
          provenance_ids: ['dota-shipped-baseline-v1'],
          side_labels: ['Radiant', 'Dire'],
        },
      ],
    },
    {
      game_type: 2,
      current_default: null,
      catalogs: [
        {
          key: 'deadlock',
          version: '1',
          game_type: 2,
          digest:
            'e068be88c995ae03dc1d812401c091705b8aa8e661971efbf770a97aa11a6fee',
          build: '6899 (SourceRevision 11312395, VersionDate Dec 06 2026)',
          source_url:
            'https://github.com/SteamDatabase/GameTracking-Deadlock/blob/741383d8ab9953c63d42ebff59b51ea180805e1f/game/citadel/pak01_dir/scripts/heroes.vdata',
          retrieved_at: '2026-12-10',
          source_digest:
            '08f2549529135386935ab358b572c5abc0eca578e8d64e39bd8b6ec5317d6108',
          eligibility_policy:
            'Released heroes (EHeroDevState_Release) at build 6899, excluding heroes flagged m_bInDevelopment (ids 86 and 88). Debug-only, disabled and unreleased heroes are excluded. College Deadlock DCS Season 3 rules section 5.5.9 and Asia Pacific Pro League Season 1 and 2 rulebooks section 10.5 set Duplicate Heroes to disabled, and the APL rulebooks also set Experimental heroes to disabled; neither organizer publishes a hero-ID list, and neither defines experimental heroes as the m_bInDevelopment flag. This pool is not organizer-approved.',
          data_terms:
            "Hero numeric IDs, internal class names and English display names are taken from Deadlock game files as mirrored by SteamDatabase/GameTracking-Deadlock (commit 741383d8ab9953c63d42ebff59b51ea180805e1f; the repository carries no license). Valve's Steam Subscriber Agreement (https://store.steampowered.com/subscriber_agreement/, revision dated September 10, 2026, retrieved 2026-12-10) and video policy (https://store.steampowered.com/video_policy, retrieved 2026-12-10) govern Valve game content. SSA section 2.D permits non-commercial use of Valve game content in fan works; section 2.G restricts copying, publishing and distributing Content and Services without Valve's written consent except as the Agreement permits; the video policy forbids distributing game assets separately. DraftForge ships only the identifiers and names needed to label draft choices, and no art, audio or game files. No permission from Valve is asserted.",
          asset_terms:
            'Hero portraits are hotlinked from the community deadlock-api.com asset host (https://assets-bucket.deadlock-api.com/assets-api-res/images/heroes/, listed by https://api.deadlock-api.com/v1/assets/heroes, retrieved 2026-12-11). The images are Valve game art. DraftForge hosts and vendors no art. The asset host publishes no terms. No permission from Valve or the host is asserted.',
          catalog_verified: true,
          eligibility_verified: true,
          terms_verified: true,
          heroes: [
            { id: 1, slug: 'inferno', name: 'Infernus' },
            { id: 2, slug: 'gigawatt', name: 'Seven' },
            { id: 3, slug: 'hornet', name: 'Vindicta' },
            { id: 4, slug: 'ghost', name: 'Lady Geist' },
            { id: 6, slug: 'atlas', name: 'Abrams' },
            { id: 7, slug: 'wraith', name: 'Wraith' },
            { id: 8, slug: 'forge', name: 'McGinnis' },
            { id: 10, slug: 'chrono', name: 'Paradox' },
            { id: 11, slug: 'dynamo', name: 'Dynamo' },
            { id: 12, slug: 'kelvin', name: 'Kelvin' },
            { id: 13, slug: 'haze', name: 'Haze' },
            { id: 14, slug: 'astro', name: 'Holliday' },
            { id: 15, slug: 'bebop', name: 'Bebop' },
            { id: 16, slug: 'nano', name: 'Calico' },
            { id: 17, slug: 'orion', name: 'Grey Talon' },
            { id: 18, slug: 'krill', name: 'Mo & Krill' },
            { id: 19, slug: 'shiv', name: 'Shiv' },
            { id: 20, slug: 'tengu', name: 'Ivy' },
            { id: 25, slug: 'warden', name: 'Warden' },
            { id: 27, slug: 'yamato', name: 'Yamato' },
            { id: 31, slug: 'lash', name: 'Lash' },
            { id: 35, slug: 'viscous', name: 'Viscous' },
            { id: 50, slug: 'synth', name: 'Pocket' },
            { id: 52, slug: 'mirage', name: 'Mirage' },
            { id: 58, slug: 'viper', name: 'Vyper' },
            { id: 60, slug: 'magician', name: 'Sinclair' },
            { id: 63, slug: 'vampirebat', name: 'Mina' },
            { id: 64, slug: 'drifter', name: 'Drifter' },
            { id: 65, slug: 'priest', name: 'Venator' },
            { id: 66, slug: 'frank', name: 'Victor' },
            { id: 67, slug: 'bookworm', name: 'Paige' },
            { id: 69, slug: 'doorman', name: 'The Doorman' },
            { id: 72, slug: 'punkgoat', name: 'Billy' },
            { id: 76, slug: 'necro', name: 'Graves' },
            { id: 77, slug: 'fencer', name: 'Apollo' },
            { id: 78, slug: 'deadpack', name: 'Deadman Danny' },
            { id: 79, slug: 'familiar', name: 'Rem' },
            { id: 80, slug: 'werewolf', name: 'Silver' },
            { id: 81, slug: 'unicorn', name: 'Celeste' },
            { id: 84, slug: 'ratking', name: 'Rat King' },
            { id: 85, slug: 'chessmaster', name: 'Solomon' },
            { id: 87, slug: 'nurse', name: 'Nurse Harrow' },
          ],
        },
      ],
      configurations: [
        {
          schema_version: 1,
          game_type: 2,
          catalog_key: 'deadlock',
          catalog_version: '1',
          catalog_digest:
            'e068be88c995ae03dc1d812401c091705b8aa8e661971efbf770a97aa11a6fee',
          pool_digest:
            '2bfee536df7dcfa4a1ba40fb27b1b2c1b18cae6d190a93e9270e3cb2f81aa77e',
          eligible_hero_ids: [
            1, 2, 3, 4, 6, 7, 8, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 25,
            27, 31, 35, 50, 52, 58, 60, 63, 64, 65, 66, 67, 69, 72, 76, 77, 78,
            79, 80, 81, 84, 85, 87,
          ],
          sequence_source: { kind: 'preset', key: 'deadlock-16', version: '1' },
          sequence_digest:
            '128cc653a1470eb50b55069cdb3b36b0cef177464dae2ffe944fdeab497fdde3',
          team_size: 6,
          sequence: [
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'pick' },
          ],
          provenance_ids: [
            'dcs-season-3-groups',
            'apl-season-1',
            'apl-season-2',
          ],
          side_labels: ['Side A', 'Side B'],
        },
        {
          schema_version: 1,
          game_type: 2,
          catalog_key: 'deadlock',
          catalog_version: '1',
          catalog_digest:
            'e068be88c995ae03dc1d812401c091705b8aa8e661971efbf770a97aa11a6fee',
          pool_digest:
            '2bfee536df7dcfa4a1ba40fb27b1b2c1b18cae6d190a93e9270e3cb2f81aa77e',
          eligible_hero_ids: [
            1, 2, 3, 4, 6, 7, 8, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 25,
            27, 31, 35, 50, 52, 58, 60, 63, 64, 65, 66, 67, 69, 72, 76, 77, 78,
            79, 80, 81, 84, 85, 87,
          ],
          sequence_source: { kind: 'preset', key: 'deadlock-18', version: '1' },
          sequence_digest:
            '6b6434ee4724a1238c369c812cc1b904cd1cb1edb42cf83fa8558fe961b6dea5',
          team_size: 6,
          sequence: [
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'ban' },
            { team: 'first', action: 'ban' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
            { team: 'first', action: 'pick' },
            { team: 'second', action: 'pick' },
          ],
          provenance_ids: ['dcs-season-3-playoffs'],
          side_labels: ['Side A', 'Side B'],
        },
      ],
    },
  ],
};
