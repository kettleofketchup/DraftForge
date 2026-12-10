import { isAxiosError } from 'axios';
import api from '~/components/api/axios';
import {
  DraftCheckpointDetailSchema,
  DraftHistoryPageSchema,
  LiveDraftHistorySchema,
  LiveRoundHistorySchema,
  type DraftCheckpointDetail,
  type DraftHistoryPage,
} from './schemas';

export const HISTORY_PAGE_SIZE = 25;

function isNotFound(error: unknown): boolean {
  return isAxiosError(error) && error.response?.status === 404;
}

/** One page of a run's checkpoints, or null when the draft history is missing or not readable. */
export async function getDraftHistory(
  draftId: number,
  runId: string | null,
  cursor: number,
): Promise<DraftHistoryPage | null> {
  const params: Record<string, string | number> = {
    cursor,
    limit: HISTORY_PAGE_SIZE,
  };
  if (runId) params.run = runId;
  try {
    const response = await api.get(`/draft/${draftId}/history/`, { params });
    return DraftHistoryPageSchema.parse(response.data);
  } catch (error) {
    if (isNotFound(error)) return null;
    throw error;
  }
}

/** One immutable checkpoint, or null when it is missing or not readable. */
export async function getDraftCheckpoint(
  draftId: number,
  checkpointId: string,
): Promise<DraftCheckpointDetail | null> {
  try {
    const response = await api.get(
      `/draft/${draftId}/checkpoints/${checkpointId}/`,
    );
    return DraftCheckpointDetailSchema.parse(response.data);
  } catch (error) {
    if (isNotFound(error)) return null;
    throw error;
  }
}

/** Validates the history fields of a live draft response, leaving every other field untouched. */
export function parseLiveDraftHistory<T>(data: T): T {
  if (data == null || typeof data !== 'object') return data;
  return LiveDraftHistorySchema.parse(data) as T;
}

/** Validates the history fields of a live draft round response. */
export function parseLiveRoundHistory<T>(data: T): T {
  if (data == null || typeof data !== 'object') return data;
  return LiveRoundHistorySchema.parse(data) as T;
}

/** Same as parseLiveDraftHistory for tournament responses that embed the draft. */
export function parseTournamentDraftHistory<T>(data: T): T {
  if (data == null || typeof data !== 'object') return data;
  const draft = (data as { draft?: unknown }).draft;
  if (draft == null || typeof draft !== 'object') return data;
  return { ...data, draft: parseLiveDraftHistory(draft) };
}
