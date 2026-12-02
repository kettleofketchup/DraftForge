import { isAxiosError } from 'axios';
import api from '~/components/api/axios';
import {
  LineupHistoryPageSchema,
  LineupRevisionDetailSchema,
  type LineupHistoryPage,
  type LineupRevisionDetail,
} from './schemas';

export const LINEUP_PAGE_SIZE = 25;

function isNotFound(error: unknown): boolean {
  return isAxiosError(error) && error.response?.status === 404;
}

/** One page of a game's lineup versions, newest first; null when not readable. */
export async function getLineupHistory(
  gameId: number,
  cursor: string | null,
): Promise<LineupHistoryPage | null> {
  const params: Record<string, string | number> = { limit: LINEUP_PAGE_SIZE };
  if (cursor) params.cursor = cursor;
  try {
    const response = await api.get(`/game/${gameId}/lineup/history/`, {
      params,
    });
    return LineupHistoryPageSchema.parse(response.data);
  } catch (error) {
    if (isNotFound(error)) return null;
    throw error;
  }
}

/** One immutable lineup revision; null when missing or not readable. */
export async function getLineupRevision(
  gameId: number,
  revisionId: string,
): Promise<LineupRevisionDetail | null> {
  try {
    const response = await api.get(
      `/game/${gameId}/lineup/revisions/${revisionId}/`,
    );
    return LineupRevisionDetailSchema.parse(response.data);
  } catch (error) {
    if (isNotFound(error)) return null;
    throw error;
  }
}

/** The backend LineupError body: `{error, code}`. */
export function lineupError(error: unknown): {
  status: number | null;
  code: string | null;
  message: string;
} {
  if (isAxiosError(error)) {
    const data = error.response?.data as
      | { error?: unknown; code?: unknown; detail?: unknown }
      | undefined;
    const message =
      typeof data?.error === 'string'
        ? data.error
        : typeof data?.detail === 'string'
          ? data.detail
          : error.message;
    return {
      status: error.response?.status ?? null,
      code: typeof data?.code === 'string' ? data.code : null,
      message,
    };
  }
  return {
    status: null,
    code: null,
    message: error instanceof Error ? error.message : 'Unknown error',
  };
}
