/**
 * Game API
 *
 * API functions for game-related operations.
 */

import { z } from 'zod';
import { BracketMatchSchema } from '~/components/bracket/schemas';
import {
  LineupRevisionSchema,
  type CorrectLineupBody,
} from '~/features/game-lineups/schemas';
import type { GamesType, GameType } from '~/index';
import axios from './axios';

export async function createGame(data: Partial<GameType>): Promise<GameType> {
  const response = await axios.post(`/game/register`, data);
  return response.data as GameType;
}

export async function getGames(): Promise<GamesType> {
  const response = await axios.get<GamesType>(`/games/`);
  return response.data;
}

export async function fetchGame(pk: number): Promise<GameType> {
  const response = await axios.get<GameType>(`/games/${pk}/`);
  return response.data as GameType;
}

export async function updateGame(
  pk: number,
  data: Partial<GameType>,
): Promise<GameType> {
  const response = await axios.patch<GameType>(`/games/${pk}/`, data);
  return response.data;
}

export async function deleteGame(pk: number): Promise<void> {
  await axios.delete(`/games/${pk}/`);
}

// lock_lineup / correct_lineup in backend/tournament/views/game_lineup.py
export const LineupWriteResponseSchema = z.object({
  lineup: LineupRevisionSchema,
  game: BracketMatchSchema.optional(),
});
export type LineupWriteResponse = z.infer<typeof LineupWriteResponseSchema>;

/** Pin both current sides; 409 `stale_lineup_version` when the version moved. */
export async function lockGameLineup(
  gameId: number,
  expectedVersion: number,
): Promise<LineupWriteResponse> {
  const response = await axios.post(`/game/${gameId}/lineup/lock/`, {
    expected_version: expectedVersion,
  });
  return LineupWriteResponseSchema.parse(response.data);
}

/** Append a staff correction; the server records each side's current state. */
export async function correctGameLineup(
  gameId: number,
  body: CorrectLineupBody,
): Promise<LineupWriteResponse> {
  const response = await axios.post(`/game/${gameId}/lineup/correct/`, body);
  return LineupWriteResponseSchema.parse(response.data);
}
