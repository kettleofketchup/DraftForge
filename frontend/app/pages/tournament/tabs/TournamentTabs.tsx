import { ScrollArea, ScrollBar } from '~/components/ui/scroll-area';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '~/components/ui/tabs';
import { useTournamentDiscordAccess } from '~/features/discord-team-channels/access';
import { DiscordTab } from './DiscordTab';
import { GamesTab } from './GamesTab';
import { PlayersTab } from './PlayersTab';
import { TeamsTab } from './TeamsTab';

import { useCallback, useEffect, useMemo } from 'react';
import { useNavigate, useParams } from 'react-router';
import { useShallow } from 'zustand/react/shallow';
import { usePageNav } from '~/hooks/usePageNav';
import { useTournamentStore } from '~/store/tournamentStore';
import { useUserStore } from '~/store/userStore';

export default function TournamentTabs() {
  const { pk } = useParams<{ pk: string }>();
  const navigate = useNavigate();
  const activeTab = useTournamentStore((state) => state.activeTab);

  const handleTabChange = useCallback(
    (tab: string) => {
      // Navigate using URL path, which will update the store via TournamentDetailPage
      navigate(`/tournament/${pk}/${tab}`, { replace: true });
    },
    [pk, navigate],
  );

  const tournament = useUserStore(useShallow((state) => state.tournament));

  const playerCount = useMemo(() => {
    if (!tournament || !tournament.users) {
      return 0;
    }
    return tournament.users.length;
  }, [tournament.users]);

  const teamCount = useMemo(() => {
    if (!tournament || !tournament.teams) {
      return 0;
    }
    return tournament.teams.length;
  }, [tournament.teams]);

  const gameCount = useMemo(() => {
    if (!tournament || !tournament.games) {
      return 0;
    }
    return tournament.games.length;
  }, [tournament.games]);
  const discord = useTournamentDiscordAccess(tournament?.pk);
  const discordDenied =
    activeTab === 'discord' && !discord.allowed && !discord.pending;
  // The store can still hold the previous tournament right after navigation.
  const isInhouse =
    tournament?.tournament_type === 'inhouse' && tournament.pk === Number(pk);
  const tabDenied = discordDenied || (isInhouse && activeTab === 'bracket');
  useEffect(() => {
    if (tabDenied) navigate(`/tournament/${pk}/players`, { replace: true });
  }, [tabDenied, pk, navigate]);
  const shownTab = tabDenied ? 'players' : activeTab;

  const tabOptions = useMemo(
    () => [
      { value: 'players', label: `Players (${playerCount})` },
      { value: 'teams', label: `Teams (${teamCount})` },
      ...(isInhouse
        ? []
        : [{ value: 'bracket', label: `Bracket (${gameCount})` }]),
      ...(discord.allowed ? [{ value: 'discord', label: 'Discord' }] : []),
    ],
    [playerCount, teamCount, gameCount, isInhouse, discord.allowed],
  );

  // Register page-level nav tabs in the global navbar (mobile only)
  usePageNav(tabOptions, shownTab, handleTabChange);

  return (
    <Tabs value={shownTab} onValueChange={handleTabChange} className="w-full">
      {/* Desktop: Full tabs */}
      <ScrollArea className="hidden md:block w-full whitespace-nowrap pb-2">
        <TabsList
          className="inline-flex w-full min-w-max gap-1 sm:gap-2"
          data-testid="tournamentTabsList"
        >
          <TabsTrigger
            className="flex-1 min-w-[100px] min-h-11"
            value="players"
            data-testid="playersTab"
          >
            Players ({playerCount})
          </TabsTrigger>
          <TabsTrigger
            className="flex-1 min-w-[100px] min-h-11"
            value="teams"
            data-testid="teamsTab"
          >
            Teams ({teamCount})
          </TabsTrigger>
          {!isInhouse && (
            <TabsTrigger
              className="flex-1 min-w-[100px] min-h-11"
              value="bracket"
              data-testid="bracketTab"
            >
              Bracket ({gameCount})
            </TabsTrigger>
          )}
          {discord.allowed && (
            <TabsTrigger
              className="flex-1 min-w-[100px] min-h-11"
              value="discord"
              data-testid="discordTab"
            >
              Discord
            </TabsTrigger>
          )}
        </TabsList>
        <ScrollBar orientation="horizontal" className="h-1.5" />
      </ScrollArea>
      <TabsContent value="players" data-testid="playersTabContent">
        {' '}
        <PlayersTab />
      </TabsContent>
      <TabsContent value="teams" data-testid="teamsTabContent">
        {' '}
        <TeamsTab />
      </TabsContent>
      {!isInhouse && (
        <TabsContent value="bracket" data-testid="bracketTabContent">
          {' '}
          <GamesTab />
        </TabsContent>
      )}
      {discord.allowed && (
        <TabsContent value="discord" data-testid="discordTabContent">
          <DiscordTab />
        </TabsContent>
      )}
    </Tabs>
  );
}
