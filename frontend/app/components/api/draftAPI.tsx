/**
 * Draft API
 *
 * API functions for draft and draft round operations.
 */

import {
  parseLiveDraftHistory,
  parseLiveRoundHistory,
  parseTournamentDraftHistory,
} from '~/features/draft-history/api';
import type { DraftRoundType, DraftType, TournamentType } from '~/index';
import axios from './axios';
import type {
  CreateTeamFromCaptainAPI,
  DraftResetReport,
  DraftStyleMMRsAPIReturn,
  GetDraftStyleMMRsAPI,
  InitDraftRoundsAPI,
  PickPlayerForRoundAPI,
  RebuildDraftRoundsAPI,
  UndoPickAPI,
} from './types';

// Draft CRUD
export async function fetchDraft(pk: number): Promise<DraftType> {
  const response = await axios.get<DraftType>(`/drafts/${pk}/`);
  return parseLiveDraftHistory(response.data);
}

export async function updateDraft(
  pk: number,
  data: Partial<DraftType>,
): Promise<DraftType> {
  const response = await axios.patch<DraftType>(`/drafts/${pk}/`, data);
  return parseLiveDraftHistory(response.data);
}

export async function createDraft(
  pk: number,
  data: Partial<DraftType>,
): Promise<DraftType> {
  const response = await axios.post<DraftType>(`/drafts/${pk}/`, data);
  return parseLiveDraftHistory(response.data);
}

export async function deleteDraft(pk: number): Promise<void> {
  await axios.delete(`/drafts/${pk}/`);
}

// DraftRound CRUD
export async function fetchDraftRound(pk: number): Promise<DraftRoundType> {
  const response = await axios.get<DraftRoundType>(`/draftrounds/${pk}/`);
  return parseLiveRoundHistory(response.data);
}

export async function updateDraftRound(
  pk: number,
  data: Partial<DraftRoundType>,
): Promise<DraftRoundType> {
  const response = await axios.patch<DraftRoundType>(
    `/draftrounds/${pk}/`,
    data,
  );
  return parseLiveRoundHistory(response.data);
}

export async function createDraftRound(
  pk: number,
  data: Partial<DraftRoundType>,
): Promise<DraftRoundType> {
  const response = await axios.post<DraftRoundType>(
    `/draftrounds/register`,
    data,
  );
  return parseLiveRoundHistory(response.data);
}

export async function deleteDraftRound(pk: number): Promise<void> {
  await axios.delete(`/draftrounds/${pk}/`);
}

// Draft actions (tournament-scoped)
export async function createTeamFromCaptain(
  data: CreateTeamFromCaptainAPI,
): Promise<TournamentType> {
  const response = await axios.post(
    `/tournaments/create-team-from-captain`,
    data,
  );
  return parseTournamentDraftHistory(response.data as TournamentType);
}

export type InitDraftRoundsResponse = TournamentType & {
  draft_reset?: DraftResetReport;
};

export async function initDraftRounds(
  data: InitDraftRoundsAPI,
): Promise<InitDraftRoundsResponse> {
  const response = await axios.post(`/tournaments/init-draft`, data);
  return parseTournamentDraftHistory(response.data as InitDraftRoundsResponse);
}

export async function DraftRebuild(
  data: RebuildDraftRoundsAPI,
): Promise<TournamentType> {
  const response = await axios.post(`/tournaments/draft-rebuild`, data);
  return parseTournamentDraftHistory(response.data as TournamentType);
}

export async function PickPlayerForRound(
  data: PickPlayerForRoundAPI,
): Promise<TournamentType> {
  const response = await axios.post(`/tournaments/pick_player`, data);
  return parseTournamentDraftHistory(response.data as TournamentType);
}

export async function undoLastPick(data: UndoPickAPI): Promise<TournamentType> {
  const response = await axios.post(`/tournaments/undo-pick`, data);
  return parseTournamentDraftHistory(response.data as TournamentType);
}

export async function getDraftStyleMMRs(
  data: GetDraftStyleMMRsAPI,
): Promise<DraftStyleMMRsAPIReturn> {
  const response = await axios.post(`/draft/get-style-mmrs`, data);
  return response.data as DraftStyleMMRsAPIReturn;
}

// Team draft timer controls
export async function setDraftReady(
  draftPk: number,
  ready: boolean,
): Promise<TournamentType> {
  const response = await axios.post<TournamentType>(
    `/draft/${draftPk}/ready/`,
    { ready },
  );
  return parseTournamentDraftHistory(response.data);
}

export async function startTeamDraft(draftPk: number): Promise<TournamentType> {
  const response = await axios.post<TournamentType>(`/draft/${draftPk}/start/`);
  return parseTournamentDraftHistory(response.data);
}

export async function pauseTeamDraft(draftPk: number): Promise<TournamentType> {
  const response = await axios.post<TournamentType>(`/draft/${draftPk}/pause/`);
  return parseTournamentDraftHistory(response.data);
}

export async function resumeTeamDraft(
  draftPk: number,
): Promise<TournamentType> {
  const response = await axios.post<TournamentType>(
    `/draft/${draftPk}/resume/`,
  );
  return parseTournamentDraftHistory(response.data);
}
