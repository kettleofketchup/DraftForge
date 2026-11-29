import { useMemo } from 'react';
import type { TeamType, TournamentType } from '~/components/tournament/types';
import { useDraftDisplayContext } from '~/features/draft-history/context';
import {
  HistoricalFallback,
  PinnedCurrentTeam,
} from '~/features/draft-history/PinnedDraftViews';
import { getLogger } from '~/lib/logger';
import { useUserStore } from '~/store/userStore';
import type { DraftRoundType } from '../types';
import { deriveDraftIndex } from '../utils';
import { DraftRoundCard } from './draftRoundCard';
const log = getLogger('CaptainCards');
interface CaptainCardsProps {}

export const CaptainCards: React.FC<CaptainCardsProps> = () => {
  const context = useDraftDisplayContext();
  if (context.mode === 'pinned')
    return (
      <div data-testid="legacy-pinned-round" className="flex flex-col gap-2">
        <h3 className="text-sm font-medium">
          {context.checkpoint.pick_number != null
            ? `Pick ${context.checkpoint.pick_number} · recorded`
            : 'Recorded checkpoint'}
        </h3>
        <PinnedCurrentTeam context={context} />
      </div>
    );
  if (context.mode !== 'live') return <HistoricalFallback context={context} />;
  return <LiveCaptainCards />;
};

const LiveCaptainCards: React.FC = () => {
  const draft = useUserStore((state) => state.draft);
  const curDraftRound = useUserStore((state) => state.curDraftRound);
  const draftIndex = deriveDraftIndex(draft?.draft_rounds, curDraftRound?.pk);
  const tournament: TournamentType = useUserStore((state) => state.tournament);

  const totalRounds = (tournament?.teams?.length || 0) * 4;

  // Derive current and next draft rounds with fresh team data from tournament
  const { currentRound, nextRound } = useMemo(() => {
    const rawCurrentRound =
      draftIndex >= 0 ? draft?.draft_rounds?.[draftIndex] : undefined;
    const rawNextRound =
      draftIndex >= 0 ? draft?.draft_rounds?.[draftIndex + 1] : undefined;

    // Enhance draft rounds with fresh team data from tournament
    const enhanceRound = (
      round: DraftRoundType | undefined,
    ): DraftRoundType => {
      if (!round) return {} as DraftRoundType;
      if (!tournament?.teams || !round.captain?.pk) return round;

      const freshTeam = tournament.teams.find(
        (t: TeamType) => t.captain?.pk === round.captain?.pk,
      );
      if (freshTeam) {
        return { ...round, team: freshTeam };
      }
      return round;
    };

    return {
      currentRound: enhanceRound(rawCurrentRound),
      nextRound: enhanceRound(rawNextRound),
    };
  }, [draft?.draft_rounds, draftIndex, tournament?.teams]);

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center">
        <DraftRoundCard
          draftRound={currentRound}
          maxRounds={totalRounds}
          isCur={true}
        />

        {draftIndex < totalRounds - 1 && nextRound?.pk ? (
          <div className="hidden lg:flex lg:w-full lg:pl-8">
            <DraftRoundCard
              draftRound={nextRound}
              maxRounds={totalRounds}
              isCur={false}
            />
          </div>
        ) : (
          <></>
        )}
      </div>
    </div>
  );
};
