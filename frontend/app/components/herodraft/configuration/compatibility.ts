import { SHIPPED_DOTA_ARCHIVE, type DotaArchive } from './archive.generated';
import { canonicalDigest, canonicalJSON } from './digest';
import {
  DraftConfigurationSchema,
  type DraftConfiguration,
} from './schemas.generated';
export { canonicalDigest } from './digest';

export type CompatibilityResult =
  | { status: 'supported'; config: DraftConfiguration }
  | { status: 'unsupported'; reason: string };

export function evaluateCompatibility(
  raw: unknown,
  revision: unknown,
  requestedDraftId: number,
  receivedDraftId: number,
  archive: DotaArchive = SHIPPED_DOTA_ARCHIVE,
): CompatibilityResult {
  const unsupported = (reason: string): CompatibilityResult => ({
    status: 'unsupported',
    reason,
  });
  if (
    !Number.isSafeInteger(requestedDraftId) ||
    requestedDraftId < 1 ||
    receivedDraftId !== requestedDraftId
  )
    return unsupported('draft_identity_mismatch');
  if (
    typeof revision !== 'number' ||
    !Number.isSafeInteger(revision) ||
    revision < 1
  )
    return unsupported('invalid_configuration_revision');
  const parsed = DraftConfigurationSchema.safeParse(raw);
  if (!parsed.success) return unsupported('invalid_configuration');
  const config = parsed.data;
  if (config.game_type !== 1) return unsupported('unsupported_game');
  const catalog = archive.catalogs.find(
    (c) =>
      c.game_type === 1 &&
      c.key === config.catalog_key &&
      c.version === config.catalog_version,
  );
  if (!catalog) return unsupported('unknown_catalog');
  const recognized = archive.configurations.some(
    (c) => canonicalJSON(c) === canonicalJSON(config),
  );
  if (!recognized) return unsupported('unknown_configuration');
  if (
    canonicalDigest(catalog.heroes) !== catalog.digest ||
    config.catalog_digest !== catalog.digest ||
    canonicalDigest(config.eligible_hero_ids) !== config.pool_digest ||
    canonicalDigest(config.sequence) !== config.sequence_digest
  )
    return unsupported('configuration_digest_mismatch');
  const heroes = new Map(catalog.heroes.map((h) => [h.id, h.slug]));
  if (
    heroes.size !== catalog.heroes.length ||
    new Set(config.eligible_hero_ids).size !==
      config.eligible_hero_ids.length ||
    config.eligible_hero_ids.some((id) => !heroes.has(id)) ||
    config.sequence.length > config.eligible_hero_ids.length ||
    ['first', 'second'].some(
      (team) =>
        config.sequence.filter((s) => s.team === team && s.action === 'pick')
          .length !== config.team_size,
    )
  )
    return unsupported('invalid_configuration');
  for (const historical of archive.catalogs) {
    if (historical.game_type !== 1 || historical.key !== catalog.key) continue;
    if (
      historical.heroes.some(
        (h) => heroes.has(h.id) && heroes.get(h.id) !== h.slug,
      )
    )
      return unsupported('catalog_lineage_mismatch');
  }
  return { status: 'supported', config };
}
