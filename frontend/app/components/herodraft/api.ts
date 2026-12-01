import { z } from 'zod';
import api from '~/components/api/axios';
import { getLogger } from '~/lib/logger';
import { getServerNowISO, useHeroDraftStore } from '~/store/heroDraftStore';
import {
  SupportedOptionsSchema,
  type SupportedOptions,
} from './configuration/schemas.generated';
import {
  StaleDispatchError,
  type DraftDispatchToken,
} from './configuration/tokens';
import { DraftTeamSchema, HeroDraftSchema } from './schemas';
import type { HeroDraft } from './types';

const log = getLogger('herodraft:api');
const responseTokens = new WeakMap<HeroDraft, DraftDispatchToken>();

export function assertCurrentDraftResponse(draft: HeroDraft): void {
  const store = useHeroDraftStore.getState();
  const token = responseTokens.get(draft);
  if (!token && store._currentDraftId !== draft.id) return;
  if (!token || !store.isDispatchTokenCurrent(token))
    throw new StaleDispatchError('obsolete response');
}

export interface CreateHeroDraftOptions {
  radiantTeamId?: number;
  direTeamId?: number;
}

function parseDraft(raw: unknown, draftId?: number): HeroDraft {
  const parsed = HeroDraftSchema.safeParse(raw);
  if (!parsed.success) {
    log.error('herodraft_response_contract_defect', { draft_id: draftId });
    const store = useHeroDraftStore.getState();
    if (draftId !== undefined && store._currentDraftId === draftId) {
      store.revokeAcceptance('invalid_full_state', { requestRecovery: true });
    }
    throw parsed.error;
  }
  return parsed.data;
}

export async function createHeroDraft(
  gameId: number,
  options?: CreateHeroDraftOptions,
): Promise<HeroDraft> {
  const response = await api.post(`/games/${gameId}/create-herodraft/`, {
    radiant_team_id: options?.radiantTeamId,
    dire_team_id: options?.direTeamId,
  });
  return parseDraft(response.data);
}

export async function getHeroDraft(draftId: number): Promise<HeroDraft> {
  const response = await api.get(`/herodraft/${draftId}/`);
  return parseDraft(response.data, draftId);
}

export async function getHeroDraftOptions(
  gameType: number,
): Promise<SupportedOptions> {
  const response = await api.get('/herodraft/options/', {
    params: { game_type: gameType },
  });
  return SupportedOptionsSchema.parse(response.data);
}

/** Only a bracket reset of a draft this tab has not opened may use a bare ID. */
export type DraftTarget = DraftDispatchToken | number;

export function requireDispatchToken(
  token: DraftDispatchToken,
): DraftDispatchToken {
  if (
    typeof token !== 'object' ||
    token === null ||
    !useHeroDraftStore.getState().isDispatchTokenCurrent(token)
  )
    throw new StaleDispatchError('configuration changed');
  return token;
}

async function mutateDraft(
  target: DraftDispatchToken,
  action: string,
  body?: object,
): Promise<HeroDraft> {
  const token = requireDispatchToken(target);
  const response = await api.post(
    `/herodraft/${token.draft_id}/${action}/`,
    body,
  );
  requireDispatchToken(token);
  const draft = parseDraft(response.data, token.draft_id);
  if (!useHeroDraftStore.getState().confirmResponseState(draft))
    throw new StaleDispatchError('unsupported response');
  responseTokens.set(draft, token);
  return draft;
}

export const setReady = (target: DraftDispatchToken): Promise<HeroDraft> =>
  mutateDraft(target, 'set-ready');
export const triggerRoll = (target: DraftDispatchToken): Promise<HeroDraft> =>
  mutateDraft(target, 'trigger-roll');
export const abandonDraft = (target: DraftDispatchToken): Promise<HeroDraft> =>
  mutateDraft(target, 'abandon');
export async function resetDraft(target: DraftTarget): Promise<HeroDraft> {
  // A bracket reset of a draft this tab has not opened has no catalog UI to protect.
  if (typeof target !== 'number') return mutateDraft(target, 'reset');
  if (useHeroDraftStore.getState()._currentDraftId === target)
    throw new StaleDispatchError('open draft requires a dispatch token');
  const response = await api.post(`/herodraft/${target}/reset/`);
  return parseDraft(response.data);
}
export const pauseDraft = (target: DraftDispatchToken): Promise<HeroDraft> =>
  mutateDraft(target, 'pause');
export const resumeDraft = (target: DraftDispatchToken): Promise<HeroDraft> =>
  mutateDraft(target, 'resume');

export function submitChoice(
  target: DraftDispatchToken,
  choiceType: 'pick_order' | 'side',
  value: 'first' | 'second' | 'radiant' | 'dire',
): Promise<HeroDraft> {
  return mutateDraft(target, 'submit-choice', {
    choice_type: choiceType,
    value,
  });
}

export async function submitPick(
  target: DraftDispatchToken,
  heroId: number,
): Promise<HeroDraft> {
  const token = requireDispatchToken(target);
  const startedAtMs = performance.now();
  log.info('pick_submit_started', {
    draft_id: token.draft_id,
    hero_id: heroId,
  });
  try {
    // client_picked_at uses the server-clock offset learned from ticks.
    const draft = await mutateDraft(token, 'submit-pick', {
      hero_id: heroId,
      client_picked_at: getServerNowISO(),
    });
    log.info('pick_submit_succeeded', {
      draft_id: token.draft_id,
      hero_id: heroId,
      duration_ms: Math.round(performance.now() - startedAtMs),
    });
    return draft;
  } catch (err) {
    log.error('pick_submit_failed', {
      draft_id: token.draft_id,
      hero_id: heroId,
      duration_ms: Math.round(performance.now() - startedAtMs),
      error: err instanceof Error ? err.name : 'unknown',
    });
    throw err;
  }
}

// Mirrors draft.serializers.hero.HeroDraftEventSerializer.
const EventResponseSchema = z.object({
  id: z.number().int(),
  event_type: z.string(),
  draft_team: DraftTeamSchema.nullable(),
  metadata: z.record(z.string(), z.unknown()),
  created_at: z.string(),
});
export type HeroDraftEventResponse = z.infer<typeof EventResponseSchema>;

export async function listEvents(
  draftId: number,
): Promise<HeroDraftEventResponse[]> {
  const response = await api.get(`/herodraft/${draftId}/list-events/`);
  return z.array(EventResponseSchema).parse(response.data);
}

export async function listAvailableHeroes(
  draftId: number,
): Promise<{ available_heroes: number[] }> {
  const response = await api.get(
    `/herodraft/${draftId}/list-available-heroes/`,
  );
  return z
    .object({ available_heroes: z.array(z.number().int().min(1).max(32767)) })
    .parse(response.data);
}
