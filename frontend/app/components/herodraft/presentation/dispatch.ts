import {
  SHIPPED_ARCHIVE,
  type ShippedArchive,
} from '../configuration/archive.generated';
import { archiveGame } from '../configuration/compatibility';
import type { DraftConfiguration } from '../configuration/schemas.generated';
import { presentationForDeadlock } from './deadlock';
import { presentationForDota } from './dota';
import type { HeroDraftPresentation } from './types';

export function presentationForConfiguration(
  config: DraftConfiguration,
  archive: ShippedArchive = SHIPPED_ARCHIVE,
): HeroDraftPresentation | null {
  if (config.game_type === 1) return presentationForDota(config);
  if (config.game_type !== 2 || config.catalog_key !== 'deadlock') return null;
  const catalog = archiveGame(2, archive)?.catalogs.find(
    (c) => c.key === config.catalog_key && c.version === config.catalog_version,
  );
  return catalog ? presentationForDeadlock(config, catalog) : null;
}
