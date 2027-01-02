import {
  useMutation,
  useQueryClient,
  type QueryClient,
  type QueryKey,
} from '@tanstack/react-query';
import { toast } from 'sonner';
import { leagueKeys } from '~/components/league/hooks/leagueKeys';
import { extractApiError, extractApiErrorCode } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import {
  addTeamMember,
  assignTeamDivision,
  cancelMatch,
  changeMemberRole,
  confirmMatch,
  createDivision,
  createSeason,
  createSeasonTemplate,
  decideTeam,
  deleteDivision,
  deleteSeasonTemplate,
  enterResult,
  generateRound,
  proposeReschedule,
  registerTeam,
  rejectReport,
  removeTeamMember,
  renameTeam,
  reportMatch,
  respondReport,
  respondReschedule,
  saveSeasonAsTemplate,
  setMatchTime,
  transitionSeason,
  updateDivision,
  updateMySeasonNotifications,
  updateSeason,
  updateSeasonNotifications,
  updateSeasonSettings,
  updateSeasonTemplate,
  withdrawReschedule,
  withdrawTeam,
} from './api';
import {
  extractMmrCap,
  mmrCapErrorMessage,
  type MmrCapNameOf,
} from './mmrCapError';
import { useSeasonViewerPk } from './queries';
import { isMyNotificationsKey, seasonKeys } from './queryKeys';
import type {
  DivisionCreate,
  DivisionUpdate,
  MemberAdd,
  MemberRole,
  NotificationConfig,
  ReportedGame,
  ResultRequest,
  SaveAsTemplate,
  SeasonCreateBody,
  SeasonDetail,
  SeasonMatchOut,
  SeasonStatus,
  SeasonTemplateWrite,
  SeasonUpdatePatch,
  TeamDecision,
  TeamRegistration,
  TeamRename,
} from './schemas';

const log = getLogger('Seasons');

type SeasonRef = Pick<SeasonDetail, 'pk' | 'league_id'>;

/** The server's `{detail, code}` body as one toast line, e.g. "No teams (teams_pending)"; MMR cap refusals get their own text. */
export function seasonErrorMessage(
  err: unknown,
  fallback: string,
  nameOf?: MmrCapNameOf,
): string {
  const cap = extractMmrCap(err);
  if (cap) {
    log.debug('season_mmr_cap_error', cap);
    return mmrCapErrorMessage(cap, nameOf);
  }
  const detail = extractApiError(err) ?? fallback;
  const { code } = extractApiErrorCode(err);
  return code ? `${detail} (${code})` : detail;
}

export function toastSeasonError(
  err: unknown,
  fallback: string,
  nameOf?: MmrCapNameOf,
): void {
  log.warn(fallback, { error: err, code: extractApiErrorCode(err).code });
  toast.error(seasonErrorMessage(err, fallback, nameOf));
}

/** The server's text when a template name is already used, for the name field. */
export function templateNameTakenMessage(err: unknown): string | undefined {
  return extractApiErrorCode(err).code === 'template_name_taken'
    ? (extractApiError(err) ?? 'That name is already used')
    : undefined;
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
    mutationFn: (body: SeasonCreateBody) => createSeason(leagueId, body),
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
      changeMemberRole(season.pk, teamId, userId, {
        role,
        override_mmr_cap: false,
      }),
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

type MatchRef = Pick<SeasonMatchOut, 'pk' | 'stage'>;

/** A decided or reported match changes the table; a playoff final also the list's champion. */
function resultKeys(
  viewerPk: number | null,
  season: SeasonRef,
  match: MatchRef,
): QueryKey[] {
  const keys: QueryKey[] = [
    seasonKeys.season(viewerPk, season.pk),
    seasonKeys.matchesAll(viewerPk, season.pk),
    seasonKeys.standings(viewerPk, season.pk),
  ];
  if (match.stage === 'playoff')
    keys.push(seasonKeys.list(viewerPk, season.league_id));
  return keys;
}

function useResultMutation<V extends { match: MatchRef }>(
  season: SeasonRef,
  fn: (vars: V) => Promise<SeasonMatchOut>,
) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: fn,
    onSuccess: (_data, vars) =>
      invalidate(client, resultKeys(viewerPk, season, vars.match)),
  });
}

export interface ReportMatchVars {
  match: MatchRef;
  games: ReportedGame[];
}

export function useReportMatch(season: SeasonRef) {
  return useResultMutation(season, ({ match, games }: ReportMatchVars) =>
    reportMatch(season.pk, match.pk, { games }),
  );
}

export interface RespondReportVars {
  match: MatchRef;
  agree: boolean;
  reason: string;
}

export function useRespondReport(season: SeasonRef) {
  return useResultMutation(
    season,
    ({ match, agree, reason }: RespondReportVars) =>
      respondReport(season.pk, match.pk, { agree, reason }),
  );
}

export interface MatchVars {
  match: MatchRef;
}

export function useConfirmMatch(season: SeasonRef) {
  return useResultMutation(season, ({ match }: MatchVars) =>
    confirmMatch(season.pk, match.pk),
  );
}

export function useRejectReport(season: SeasonRef) {
  return useResultMutation(season, ({ match }: MatchVars) =>
    rejectReport(season.pk, match.pk),
  );
}

export interface EnterResultVars {
  match: MatchRef;
  body: ResultRequest;
}

export function useEnterResult(season: SeasonRef) {
  return useResultMutation(season, ({ match, body }: EnterResultVars) =>
    enterResult(season.pk, match.pk, body),
  );
}

export interface CancelMatchVars {
  match: MatchRef;
  reason: string;
}

export function useCancelMatch(season: SeasonRef) {
  return useResultMutation(season, ({ match, reason }: CancelMatchVars) =>
    cancelMatch(season.pk, match.pk, { reason }),
  );
}

function useMatchTimeMutation<V, R>(
  season: SeasonRef,
  fn: (vars: V) => Promise<R>,
) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: fn,
    onSuccess: () =>
      invalidate(client, [seasonKeys.matchesAll(viewerPk, season.pk)]),
  });
}

export interface SetMatchTimeVars {
  matchId: number;
  scheduledAt: string;
}

export function useSetMatchTime(season: SeasonRef) {
  return useMatchTimeMutation(
    season,
    ({ matchId, scheduledAt }: SetMatchTimeVars) =>
      setMatchTime(season.pk, matchId, { scheduled_at: scheduledAt }),
  );
}

export interface ProposeRescheduleVars {
  matchId: number;
  proposedAt: string;
}

export function useProposeReschedule(season: SeasonRef) {
  return useMatchTimeMutation(
    season,
    ({ matchId, proposedAt }: ProposeRescheduleVars) =>
      proposeReschedule(season.pk, matchId, { proposed_at: proposedAt }),
  );
}

export interface ProposalVars {
  matchId: number;
  proposalId: number;
}

export interface RespondRescheduleVars extends ProposalVars {
  accept: boolean;
}

export function useRespondReschedule(season: SeasonRef) {
  return useMatchTimeMutation(
    season,
    ({ matchId, proposalId, accept }: RespondRescheduleVars) =>
      respondReschedule(season.pk, matchId, proposalId, { accept }),
  );
}

export function useWithdrawReschedule(season: SeasonRef) {
  return useMatchTimeMutation(season, ({ matchId, proposalId }: ProposalVars) =>
    withdrawReschedule(season.pk, matchId, proposalId),
  );
}

/** Generates the next Swiss round; `round` lets the server refuse a double click. */
export function useGenerateRound(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: (round: number) => generateRound(season.pk, { round }),
    onSuccess: () =>
      invalidate(client, [
        seasonKeys.season(viewerPk, season.pk),
        seasonKeys.matchesAll(viewerPk, season.pk),
      ]),
  });
}

export function useUpdateSeasonSettings(leagueId: number) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: (enabled: boolean) =>
      updateSeasonSettings(leagueId, { enabled }),
    onSuccess: () =>
      invalidate(client, [
        seasonKeys.settings(viewerPk, leagueId),
        leagueKeys.all,
        seasonKeys.list(viewerPk, leagueId),
      ]),
  });
}

export interface UpdateTemplateVars {
  templateId: number;
  body: SeasonTemplateWrite;
}

export function useTemplateMutations(leagueId: number) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  const onSuccess = () =>
    invalidate(client, [seasonKeys.templates(viewerPk, leagueId)]);
  const create = useMutation({
    mutationFn: (body: SeasonTemplateWrite) =>
      createSeasonTemplate(leagueId, body),
    onSuccess,
  });
  const update = useMutation({
    mutationFn: ({ templateId, body }: UpdateTemplateVars) =>
      updateSeasonTemplate(leagueId, templateId, body),
    onSuccess,
  });
  const remove = useMutation({
    mutationFn: (templateId: number) =>
      deleteSeasonTemplate(leagueId, templateId),
    onSuccess,
  });
  return { create, update, remove };
}

export function useSaveAsTemplate(season: SeasonRef) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: (body: SaveAsTemplate) => saveSeasonAsTemplate(season.pk, body),
    onSuccess: () =>
      invalidate(client, [seasonKeys.templates(viewerPk, season.league_id)]),
  });
}

export function useUpdateSeasonNotifications(seasonId: number) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: (body: NotificationConfig) =>
      updateSeasonNotifications(seasonId, body),
    onSuccess: () =>
      invalidate(client, [seasonKeys.notifications(viewerPk, seasonId)]),
  });
}

export function useSetUpdatesMuted(seasonId: number) {
  const client = useQueryClient();
  const viewerPk = useSeasonViewerPk();
  return useMutation({
    mutationFn: (muted: boolean) =>
      updateMySeasonNotifications(seasonId, { updates_muted: muted }),
    onSuccess: (data) => {
      client.setQueryData(seasonKeys.myNotifications(viewerPk, seasonId), data);
      return client.invalidateQueries({
        queryKey: seasonKeys.all(viewerPk),
        predicate: (query) => isMyNotificationsKey(query.queryKey),
      });
    },
  });
}
