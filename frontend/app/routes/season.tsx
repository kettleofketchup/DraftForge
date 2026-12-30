import { useCallback, useMemo, type ReactNode } from 'react';
import { useNavigate, useParams } from 'react-router';
import { useLeague } from '~/components/league';
import { Spinner } from '~/components/ui/spinner';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '~/components/ui/tabs';
import {
  ManageTab,
  PlayoffBracket,
  ScheduleTab,
  SeasonHeader,
  SeasonOverviewTab,
  SeasonTeamsTable,
  StandingsTab,
  useSeason,
  useSeasonTeams,
  useTeamDecisionActions,
} from '~/features/seasons';
import type { SeasonDetail } from '~/features/seasons/schemas';
import { usePageNav } from '~/hooks/usePageNav';
import { generateMeta } from '~/lib/seo';
import { cn } from '~/lib/utils';

export function meta() {
  return generateMeta({
    title: 'Season',
    description: 'League season schedule, teams and standings',
  });
}

interface SeasonTab {
  value: string;
  label: string;
  render: (season: SeasonDetail) => ReactNode;
}

function TeamsPanel({ season }: { season: SeasonDetail }) {
  const { data, isLoading, isError } = useSeasonTeams(season.pk);
  const decisions = useTeamDecisionActions(season);
  const canManage = season.viewer.can_manage;
  const divisionNames = useMemo(
    () => Object.fromEntries(season.divisions.map((d) => [d.pk, d.name])),
    [season.divisions],
  );
  if (isLoading) {
    return (
      <div className="flex justify-center py-8">
        <Spinner className="size-6 text-muted-foreground" />
      </div>
    );
  }
  if (isError || !data) {
    return (
      <p className="py-8 text-center text-error" role="alert">
        Could not load the teams.
      </p>
    );
  }
  return (
    <>
      <SeasonTeamsTable
        teams={data}
        divisionNames={divisionNames}
        columns={
          season.divisions.length > 1
            ? undefined
            : ['team', 'captain', 'players', 'average_mmr', 'status']
        }
        actions={canManage ? decisions.actions : undefined}
        pending={decisions.pending}
      />
      {canManage && decisions.dialogs}
    </>
  );
}

const SEASON_TABS: SeasonTab[] = [
  {
    value: 'overview',
    label: 'Overview',
    render: (s) => <SeasonOverviewTab season={s} />,
  },
  { value: 'teams', label: 'Teams', render: (s) => <TeamsPanel season={s} /> },
  {
    value: 'schedule',
    label: 'Schedule',
    render: (s) => <ScheduleTab season={s} />,
  },
  {
    value: 'standings',
    label: 'Standings',
    render: (s) => <StandingsTab season={s} />,
  },
  {
    value: 'playoffs',
    label: 'Playoffs',
    render: (s) => <PlayoffBracket season={s} />,
  },
];

const MANAGE_TAB: SeasonTab = {
  value: 'manage',
  label: 'Manage',
  render: (s) => <ManageTab season={s} />,
};

const GRID_COLS: Record<number, string> = {
  5: 'grid-cols-3 lg:grid-cols-5',
  6: 'grid-cols-3 lg:grid-cols-6',
};

export default function SeasonPage() {
  const { leagueId, seasonId, tab } = useParams<{
    leagueId: string;
    seasonId: string;
    tab?: string;
  }>();
  const navigate = useNavigate();
  const leaguePk = leagueId ? parseInt(leagueId, 10) : undefined;
  const seasonPk = seasonId ? parseInt(seasonId, 10) : undefined;
  const { data: season, isLoading, isError } = useSeason(seasonPk);
  const { league } = useLeague(leaguePk);

  const canManage = season?.viewer.can_manage ?? false;
  const tabs = useMemo(
    () => (canManage ? [...SEASON_TABS, MANAGE_TAB] : SEASON_TABS),
    [canManage],
  );
  const activeTab = tabs.find((t) => t.value === tab)?.value ?? 'overview';
  const handleTabChange = useCallback(
    (next: string) => {
      navigate(`/leagues/${leagueId}/seasons/${seasonId}/${next}`);
    },
    [leagueId, seasonId, navigate],
  );
  const pageNavOptions = useMemo(
    () => tabs.map((t) => ({ value: t.value, label: t.label })),
    [tabs],
  );
  usePageNav(season ? pageNavOptions : null, activeTab, handleTabChange);

  if (isLoading) {
    return (
      <div className="flex min-h-[400px] items-center justify-center">
        <Spinner className="size-8 text-muted-foreground" />
      </div>
    );
  }
  if (isError || !season || season.league_id !== leaguePk) {
    return (
      <div
        className="py-12 text-center text-error"
        role="alert"
        data-testid="season-not-found"
      >
        Season not found
      </div>
    );
  }

  return (
    <div
      className="container mx-auto flex flex-col gap-6 px-4 py-6"
      data-testid="season-page"
    >
      <div className="flex flex-col gap-6 rounded-lg border border-border bg-base-200/50 p-4 md:p-6">
        <SeasonHeader season={season} league={league} />
        <Tabs
          value={activeTab}
          onValueChange={handleTabChange}
          className="w-full"
        >
          <TabsList
            className={cn(
              'hidden w-full md:grid',
              GRID_COLS[tabs.length] ?? 'grid-cols-5',
            )}
          >
            {tabs.map((t) => (
              <TabsTrigger
                key={t.value}
                value={t.value}
                data-testid={`season-tab-${t.value}`}
              >
                {t.label}
              </TabsTrigger>
            ))}
          </TabsList>
          {tabs.map((t) => (
            <TabsContent key={t.value} value={t.value} className="mt-6">
              {t.render(season)}
            </TabsContent>
          ))}
        </Tabs>
      </div>
    </div>
  );
}
