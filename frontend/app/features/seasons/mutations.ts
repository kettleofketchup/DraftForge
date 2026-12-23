import {
  useMutation,
  useQueryClient,
  type QueryClient,
  type QueryKey,
} from '@tanstack/react-query';
import { toast } from 'sonner';
import { extractApiError, extractApiErrorCode } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import {
  addTeamMember,
  assignTeamDivision,
  changeMemberRole,
  createDivision,
  createSeason,
  decideTeam,
  deleteDivision,
  registerTeam,
  removeTeamMember,
  renameTeam,
  transitionSeason,
  updateDivision,
  updateSeason,
  withdrawTeam,
} from './api';
import { useSeasonViewerPk } from './queries';
import { seasonKeys } from './queryKeys';
import type {
  DivisionCreate,
  DivisionUpdate,
  MemberAdd,
  MemberRole,
  SeasonCreate,
  SeasonDetail,
  SeasonStatus,
  SeasonUpdatePatch,
  TeamDecision,
  TeamRegistration,
  TeamRename,
} from './schemas';

const log = getLogger('Seasons');

type SeasonRef = Pick<SeasonDetail, 'pk' | 'league_id'>;

/** The server's `{detail, code}` body as one toast line, e.g. "No teams (teams_pending)". */
export function seasonErrorMessage(err: unknown, fallback: string): string {
  const detail = extractApiError(err) ?? fallback;
  const { code } = extractApiErrorCode(err);
  return code ? `${detail} (${code})` : detail;
}

export function toastSeasonError(err: unknown, fallback: string): void {
  log.warn(fallback, { error: err, code: extractApiErrorCode(err).code });
  toast.error(seasonErrorMessage(err, fallback));
}

async function invalidate(client: QueryClient, keys: QueryKey[]) {
  await Promise.all(
    keys.map((queryKey) => client.invalidateQueries({ queryKey })),
  );
}

/** Transitions that create or cancel matches, so the schedule and table change. */
const MATCH_CHANGING: readonly SeasonStatus[] = [
  'regular_season',
  'playoffs',
  'cancelled',
];

export function useCreateSeason(leagueId: number) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: (body: SeasonCreate) => createSeason(leagueId, body),
    onSuccess: () => invalidate(client, [seasonKeys.list(viewerPk, leagueId)]),
  });
}

export function useUpdateSeason(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: (body: SeasonUpdatePatch) => updateSeason(season.pk, body),
    onSuccess: () =>
      invalidate(client, [
        seasonKeys.season(viewerPk, season.pk),
        seasonKeys.list(viewerPk, season.league_id),
      ]),
  });
}

export function useTransitionSeason(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: (to: SeasonStatus) => transitionSeason(season.pk, { to }),
    onSuccess: (_data, to) => {
      const keys: QueryKey[] = [
        seasonKeys.season(viewerPk, season.pk),
        seasonKeys.list(viewerPk, season.league_id),
      ];
      if (MATCH_CHANGING.includes(to)) {
        keys.push(
          seasonKeys.matchesAll(viewerPk, season.pk),
          seasonKeys.standings(viewerPk, season.pk),
        );
      }
      return invalidate(client, keys);
    },
  });
}

function teamWriteKeys(viewerPk: number | null, season: SeasonRef): QueryKey[] {
  return [
    seasonKeys.season(viewerPk, season.pk),
    seasonKeys.teams(viewerPk, season.pk),
    seasonKeys.list(viewerPk, season.league_id),
  ];
}

export interface DecideTeamVars {
  teamId: number;
  body: TeamDecision;
}

export function useDecideTeam(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: ({ teamId, body }: DecideTeamVars) =>
      decideTeam(season.pk, teamId, body),
    onSuccess: () => invalidate(client, teamWriteKeys(viewerPk, season)),
  });
}

export interface AssignDivisionVars {
  teamId: number;
  divisionId: number;
}

export function useAssignDivision(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: ({ teamId, divisionId }: AssignDivisionVars) =>
      assignTeamDivision(season.pk, teamId, { division_id: divisionId }),
    onSuccess: () => invalidate(client, teamWriteKeys(viewerPk, season)),
  });
}

export interface UpdateDivisionVars {
  divisionId: number;
  body: Partial<DivisionUpdate>;
}

export function useDivisionMutations(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  const onSuccess = () =>
    invalidate(client, [
      seasonKeys.season(viewerPk, season.pk),
      seasonKeys.teams(viewerPk, season.pk),
    ]);
  const create = useMutation({
    mutationFn: (body: DivisionCreate) => createDivision(season.pk, body),
    onSuccess,
  });
  const update = useMutation({
    mutationFn: ({ divisionId, body }: UpdateDivisionVars) =>
      updateDivision(season.pk, divisionId, body),
    onSuccess,
  });
  const remove = useMutation({
    mutationFn: (divisionId: number) => deleteDivision(season.pk, divisionId),
    onSuccess,
  });
  return { create, update, remove };
}

export function useRegisterTeam(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: (body: TeamRegistration) => registerTeam(season.pk, body),
    onSuccess: () => invalidate(client, teamWriteKeys(viewerPk, season)),
  });
}

function rosterKeys(viewerPk: number | null, season: SeasonRef): QueryKey[] {
  return [
    seasonKeys.season(viewerPk, season.pk),
    seasonKeys.teams(viewerPk, season.pk),
  ];
}

export interface AddMemberVars {
  teamId: number;
  body: MemberAdd;
}

export function useAddMember(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: ({ teamId, body }: AddMemberVars) =>
      addTeamMember(season.pk, teamId, body),
    onSuccess: () => invalidate(client, rosterKeys(viewerPk, season)),
  });
}

export interface MemberVars {
  teamId: number;
  userId: number;
}

export function useRemoveMember(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: ({ teamId, userId }: MemberVars) =>
      removeTeamMember(season.pk, teamId, userId),
    onSuccess: () => invalidate(client, rosterKeys(viewerPk, season)),
  });
}

export interface ChangeRoleVars extends MemberVars {
  role: MemberRole;
}

export function useChangeRole(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: ({ teamId, userId, role }: ChangeRoleVars) =>
      changeMemberRole(season.pk, teamId, userId, { role }),
    onSuccess: () => invalidate(client, rosterKeys(viewerPk, season)),
  });
}

export interface RenameTeamVars {
  teamId: number;
  body: TeamRename;
}

export function useRenameTeam(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: ({ teamId, body }: RenameTeamVars) =>
      renameTeam(season.pk, teamId, body),
    onSuccess: () => invalidate(client, rosterKeys(viewerPk, season)),
  });
}

export function useWithdrawTeam(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: (teamId: number) => withdrawTeam(season.pk, teamId),
    onSuccess: () =>
      invalidate(client, [
        ...teamWriteKeys(viewerPk, season),
        seasonKeys.matchesAll(viewerPk, season.pk),
        seasonKeys.standings(viewerPk, season.pk),
      ]),
  });
}
