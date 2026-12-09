/**
 * Immutable team history E2E fixtures (backend tests.populate.team_history).
 *
 * Fixture key `immutable-team-history`, in two parts the specs reset apart:
 *
 * - `draft`: a snake draft whose picks 1-2 were imported without history and
 *   picks 3-4 were captured. Afterwards Alpha was renamed and swapped
 *   captain/deputy, Charlie subbed a stand-in for its pick 3 player, Delta's
 *   pick 4 player dropped out, a Bravo rating went up, a player still in the
 *   pool at pick 4 was re-rated and a Bravo member was deleted. Delta and its
 *   captain have long names to exercise wrapping. A second tournament holds a
 *   restarted draft with two runs.
 * - `lineups`: a game locked as lineup v1 before Alpha was renamed and got a
 *   new captain and a Bravo member was deleted, plus a completed game
 *   imported as unknown before rollout.
 */

import type { BrowserContext } from '@playwright/test';
import { API_URL } from './base-url';

export const TEAM_HISTORY_KEY = 'immutable-team-history';

type TeamKey = 'alpha' | 'bravo' | 'charlie' | 'delta';

export interface TeamHistoryData {
  key: string;
  staff_pk: number;
  viewer_pk: number;
  tournament_pk: number;
  draft_pk: number;
  run_id: string;
  checkpoints: { pick_3: string; pick_4: string };
  legacy_round_pks: number[];
  teams: Record<TeamKey, number>;
  original_names: Record<TeamKey, string>;
  renamed_alpha: string;
  original_alpha: { captain_pk: number; deputy_pk: number };
  current_alpha: { captain_pk: number; deputy_pk: number };
  rated_pk: number;
  original_mmr: number;
  current_mmr: number;
  pool_rated_pk: number;
  pool_original_mmr: number;
  pool_current_mmr: number;
  long_names: { team: string; captain: string; captain_pk: number };
  substituted_out_pk: number;
  substitute_pk: number;
  dropped_out_pk: number;
  departed_pk: number;
  restart: {
    tournament_pk: number;
    draft_pk: number;
    run_ids: string[];
    repick_pk: number;
    first_round_pk: number;
  };
  lineups: {
    tournament_pk: number;
    teams: Record<'alpha' | 'bravo' | 'charlie', number>;
    original_names: Record<'alpha' | 'bravo' | 'charlie', string>;
    renamed_alpha: string;
    original_alpha_captain_pk: number;
    current_alpha_captain_pk: number;
    captain_pk: number;
    departed_pk: number;
    locked_game_pk: number;
    locked_revision_id: string;
    unknown_game_pk: number;
  };
}

/** `draft`: the draft tournaments; `lineups`: the lineup tournament. */
export type TeamHistoryScope = 'draft' | 'lineups';

/** Rebuild one part of the fixture through the real services. */
export async function resetTeamHistory(
  context: BrowserContext,
  scope: TeamHistoryScope,
): Promise<TeamHistoryData> {
  const resp = await context.request.post(
    `${API_URL}/tests/team-history/${TEAM_HISTORY_KEY}/reset/`,
    { data: { scope } },
  );
  if (!resp.ok()) {
    throw new Error(
      `team-history reset failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<TeamHistoryData>;
}

/** The fixture's IDs as they are now (built on demand if missing). */
export async function getTeamHistory(
  context: BrowserContext,
): Promise<TeamHistoryData> {
  const resp = await context.request.get(
    `${API_URL}/tests/team-history/${TEAM_HISTORY_KEY}/`,
  );
  if (!resp.ok()) {
    throw new Error(
      `team-history data failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<TeamHistoryData>;
}
