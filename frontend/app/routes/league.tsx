import { Building2, Loader2, Pencil, Trophy } from 'lucide-react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router';
import { fetchLeague } from '~/components/api/api';
import { LEAGUE_MMR_GAME } from '~/components/game/constants';
import { EditLeagueModal, LeagueTabs, useLeague } from '~/components/league';
import { useCurrentOrganization } from '~/components/organization/hooks/useOrganization';
import { Badge } from '~/components/ui/badge';
import { PrimaryButton } from '~/components/ui/buttons';
import {
  EntityBreadcrumb,
  type BreadcrumbSegment,
} from '~/components/ui/entity-breadcrumb';
import { useMmrPendingCount, withPendingCount } from '~/features/mmr-requests';
import { useDialogOpener } from '~/hooks/useDialogOpener';
import { useProvideGameType } from '~/hooks/useGameType';
import { useMemberAccess } from '~/hooks/useMemberAccess';
import { usePageNav } from '~/hooks/usePageNav';
import { useIsLeagueAdmin, useIsLeagueStaff } from '~/hooks/usePermissions';
import { memberCountDisplay } from '~/lib/memberCountDisplay';
import { generateMeta } from '~/lib/seo';
import type { LeagueSSR } from '~/lib/ssr-types';
import { queryClient } from '~/root';
import { useLeagueStore } from '~/store/leagueStore';
import { useOrgStore } from '~/store/orgStore';
import { useUserCacheStore } from '~/store/userCacheStore';
import { useUserStore } from '~/store/userStore';
import { warmOrgTheme } from '~/theme/warm';
import type { Route } from './+types/league';

export async function loader({ params }: Route.LoaderArgs) {
  const { fetchSSR } = await import('~/lib/ssr.server');
  const league = await fetchSSR<LeagueSSR>(`/leagues/${params.leagueId}/ssr/`);
  return { league };
}

export async function clientLoader({ params }: Route.ClientLoaderArgs) {
  const pk = params.leagueId ? parseInt(params.leagueId, 10) : null;
  if (!pk) return { league: null };

  try {
    const league = await fetchLeague(pk);
    await warmOrgTheme(
      queryClient,
      league.organization?.pk ?? league.organization_id,
    );
    return { league };
  } catch {
    return { league: null };
  }
}

export function meta({ data }: Route.MetaArgs) {
  const league = data?.league as LeagueSSR | null;

  if (league?.name) {
    const orgName = league.org_name ? ` by ${league.org_name}` : '';
    return generateMeta({
      title: league.name,
      description: `${league.name}${orgName} — League standings and tournament schedule on DraftForge`,
      url: `/leagues/${league.pk}`,
    });
  }

  return generateMeta({
    title: 'League',
    description: 'League standings and tournament schedule',
  });
}

export default function LeaguePage() {
  const { leagueId, tab } = useParams<{ leagueId: string; tab?: string }>();
  const navigate = useNavigate();
  const pk = leagueId ? parseInt(leagueId, 10) : undefined;

  const { league, isLoading, error, refetch } = useLeague(pk);
  const tournaments = useUserStore((state) => state.tournaments);
  const getTournaments = useUserStore((state) => state.getTournaments);

  // League MMR snapshots are single-game, so league pages are that game's context.
  useProvideGameType(LEAGUE_MMR_GAME);

  const [activeTab, setActiveTab] = useState(tab || 'info');
  const [editModalOpen, setEditModalOpen] = useState(false);
  const editOpener = useDialogOpener(editModalOpen);

  useEffect(() => {
    getTournaments();
  }, [getTournaments]);

  // Sync tab with URL - only react to URL changes
  useEffect(() => {
    if (tab && tab !== activeTab) {
      setActiveTab(tab);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  // league.organization is the slim schema; children (e.g. UsersTab) need the full org.
  useCurrentOrganization(league?.organization?.pk ?? undefined);

  useEffect(() => {
    if (league) {
      useLeagueStore.getState().setCurrentLeague(league);
    }

    return () => {
      useLeagueStore.getState().setCurrentLeague(null);
    };
  }, [league]);

  const onMemberViewerChange = useCallback(() => {
    useLeagueStore.getState().clearLeagueUsers();
    if (pk) useUserCacheStore.getState().dropScoped({ leagueId: pk });
    refetch({ silent: true });
  }, [pk, refetch]);
  const { canView: canViewMembers, settled: memberAccessSettled } =
    useMemberAccess(league, onMemberViewerChange);

  useEffect(() => {
    if (memberAccessSettled && !canViewMembers && activeTab === 'users') {
      setActiveTab('info');
    }
  }, [memberAccessSettled, canViewMembers, activeTab]);

  const handleTabChange = useCallback(
    (newTab: string) => {
      setActiveTab(newTab);
      // Don't use replace: true - we want history entries for browser back/forward
      navigate(`/leagues/${leagueId}/${newTab}`);
    },
    [leagueId, navigate],
  );

  // league can be a number (ID) or object (from list endpoint with pk, name, organization_name)
  const leagueTournaments =
    tournaments?.filter((t) => {
      const leagueId = typeof t.league === 'object' ? t.league?.pk : t.league;
      return leagueId === pk || t.league_pk === pk;
    }) || [];

  // league.organization carries no admin ids; the full org in orgStore does.
  const currentOrg = useOrgStore((s) => s.currentOrg);
  const leagueOrg =
    currentOrg && currentOrg.pk === league?.organization?.pk
      ? currentOrg
      : null;
  const canEdit = useIsLeagueAdmin(league, leagueOrg);
  const canReviewMmr = useIsLeagueStaff(league, leagueOrg);
  const mmrPendingCount =
    useMmrPendingCount({ league: pk ?? 0 }, canReviewMmr && !!pk).data?.count ??
    0;
  const currentUserStatus = useUserStore((s) => s.currentUserStatus);
  const leagueOrgPk = league?.organization?.pk;
  const lobbyBotsAccessSettled =
    !!league &&
    currentUserStatus === 'resolved' &&
    (!leagueOrgPk || currentOrg?.pk === leagueOrgPk);

  useEffect(() => {
    if (lobbyBotsAccessSettled && !canEdit && activeTab === 'lobby-bots') {
      setActiveTab('info');
    }
  }, [lobbyBotsAccessSettled, canEdit, activeTab]);

  const seasonsEnabled = !!league?.seasons_enabled;
  useEffect(() => {
    if (league && !seasonsEnabled && activeTab === 'seasons') {
      setActiveTab('info');
    }
  }, [league, seasonsEnabled, activeTab]);

  const breadcrumbSegments = useMemo((): BreadcrumbSegment[] => {
    if (!league) return [];
    const segments: BreadcrumbSegment[] = [];

    const org =
      typeof league.organization === 'object' ? league.organization : null;
    if (league.organization_name && org) {
      segments.push({
        type: 'organization',
        label: league.organization_name,
        href: `/organizations/${org.pk}`,
      });
    }

    segments.push({
      type: 'league',
      label: league.name,
    });

    return segments;
  }, [league]);

  // Page nav options for mobile navbar dropdown
  const leagueUserPks = useLeagueStore((s) => s.leagueUserPks);
  const leagueUsersLoading = useLeagueStore((s) => s.leagueUsersLoading);
  const leagueUsersLeagueId = useLeagueStore((s) => s.leagueUsersLeagueId);
  const userCountDisplay = memberCountDisplay({
    entityId: pk,
    loadedForId: leagueUsersLeagueId,
    loading: leagueUsersLoading,
    loadedCount: leagueUserPks.length,
    fallbackCount: league?.users_count,
  });

  const pageNavOptions = useMemo(
    () => [
      { value: 'info', label: 'Info' },
      { value: 'tournaments', label: `${leagueTournaments.length} Tourneys` },
      ...(canViewMembers
        ? [{ value: 'users', label: `${userCountDisplay} Users` }]
        : []),
      { value: 'matches', label: 'Matches' },
      ...(seasonsEnabled ? [{ value: 'seasons', label: 'Seasons' }] : []),
      ...(canReviewMmr
        ? [
            {
              value: 'mmr-requests',
              label: withPendingCount('MMR requests', mmrPendingCount),
            },
          ]
        : []),
      ...(canEdit ? [{ value: 'lobby-bots', label: 'Lobby bots' }] : []),
    ],
    [
      leagueTournaments.length,
      userCountDisplay,
      canViewMembers,
      canReviewMmr,
      mmrPendingCount,
      canEdit,
      seasonsEnabled,
    ],
  );

  usePageNav(league ? pageNavOptions : null, activeTab, handleTabChange);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (error || !league) {
    return (
      <div className="text-center py-12 text-destructive">
        {error?.message || 'League not found'}
      </div>
    );
  }

  return (
    <div
      className="container mx-auto py-6 px-4 space-y-6"
      data-testid="league-page"
    >
      <div className="flex flex-col gap-6 rounded-lg border border-border bg-base-200/50 p-4 md:p-6">
        {breadcrumbSegments.length > 1 && (
          <EntityBreadcrumb segments={breadcrumbSegments} />
        )}
        {/* Header */}
        <div className="flex flex-col sm:flex-row items-start sm:justify-between gap-3">
          <div className="space-y-2 min-w-0">
            <div className="flex items-center gap-3">
              <Trophy className="h-7 w-7 md:h-8 md:w-8 text-primary shrink-0" />
              <h1 className="text-xl! md:text-3xl! font-bold truncate">
                {league.name}
              </h1>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
              {league.organization_name && (
                <Badge variant="outline" className="flex items-center gap-1">
                  <Building2 className="h-3 w-3" />
                  {league.organization_name}
                </Badge>
              )}
              {league.steam_league_id && (
                <Badge variant="secondary">
                  Steam ID: {league.steam_league_id}
                </Badge>
              )}
            </div>
          </div>

          {canEdit && (
            <PrimaryButton
              size="sm"
              {...editOpener()}
              onClick={() => setEditModalOpen(true)}
              data-testid="edit-league-button"
              className="shrink-0 w-full sm:w-auto"
            >
              <Pencil className="h-4 w-4 mr-2" />
              Edit League
            </PrimaryButton>
          )}
        </div>

        {/* Tabs */}
        <LeagueTabs
          league={league}
          tournaments={leagueTournaments}
          activeTab={activeTab}
          onTabChange={handleTabChange}
          canViewMembers={canViewMembers}
          memberAccessSettled={memberAccessSettled}
          canReviewMmr={canReviewMmr}
          canManageLobbyBots={canEdit}
          lobbyBotsAccessSettled={lobbyBotsAccessSettled}
        />
      </div>

      {/* Edit Modal */}
      {canEdit && league && (
        <EditLeagueModal
          open={editModalOpen}
          onOpenChange={setEditModalOpen}
          league={league}
          onSuccess={() => refetch({ silent: true })}
          onDeleted={() => {
            const orgPk =
              typeof league.organization === 'object'
                ? league.organization?.pk
                : null;
            navigate(orgPk ? `/organizations/${orgPk}` : '/leagues');
          }}
        />
      )}
    </div>
  );
}
