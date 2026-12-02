// Redesigned draft view with pick order + current team at top
// Full screen with alternating columns on md+ (2 cols) and xl+ (3 cols)
import { memo } from 'react';
import { Card } from '~/components/ui/card';
import { useDraftDisplayContext } from '~/features/draft-history/context';
import { PinnedDraftTeams } from '~/features/draft-history/PinnedDraftViews';
import { RecordedPickLog } from '~/features/draft-history/RecordedPickLog';
import {
  draftWsSelectors,
  useDraftWebSocketStore,
} from '~/store/draftWebSocketStore';
import { useUserStore } from '~/store/userStore';
import { TurnIndicator } from './roundView/TurnIndicator';
import {
  AvailablePlayersSection,
  CurrentTeamSection,
  PickOrderSection,
} from './sections';
import { DoublePickThreshold } from './shuffle/DoublePickThreshold';
import type { DraftRoundType } from './types';

// Granular selectors for minimal re-renders
const selectDraftRounds = (state: ReturnType<typeof useUserStore.getState>) =>
  state.draft?.draft_rounds;
const selectDraftStyle = (state: ReturnType<typeof useUserStore.getState>) =>
  state.draft?.draft_style;
const selectLatestRoundPk = (state: ReturnType<typeof useUserStore.getState>) =>
  state.draft?.latest_round;
const selectCurDraftRoundPk = (
  state: ReturnType<typeof useUserStore.getState>,
) => state.curDraftRound?.pk;
const selectCurDraftRoundChoice = (
  state: ReturnType<typeof useUserStore.getState>,
) => state.curDraftRound?.choice;
const selectCurDraftRoundPickNumber = (
  state: ReturnType<typeof useUserStore.getState>,
) => state.curDraftRound?.pick_number;

export const DraftRoundView: React.FC = memo(() => {
  // Use granular selectors - component only re-renders when these specific values change
  const draftRounds = useUserStore(selectDraftRounds);
  const draftStyle = useUserStore(selectDraftStyle);
  const latestRoundPk = useUserStore(selectLatestRoundPk);
  const curDraftRoundPk = useUserStore(selectCurDraftRoundPk);
  const curDraftRoundChoice = useUserStore(selectCurDraftRoundChoice);
  const curDraftRoundPickNumber = useUserStore(selectCurDraftRoundPickNumber);
  const timerEnabled = useDraftWebSocketStore(draftWsSelectors.timerEnabled);
  const context = useDraftDisplayContext();
  const isLive = context.mode === 'live';

  const latestRound = draftRounds?.find(
    (round: DraftRoundType) => round.pk === latestRoundPk,
  );

  const isShuffle = draftStyle === 'shuffle';

  // Early return: no draft data
  if (isLive && (!draftRounds || draftRounds.length === 0)) {
    return (
      <div className="flex-1 flex items-center justify-center">
        <div className="text-center">
          <h1 className="text-xl font-bold">No Draft Information Available</h1>
          <p className="text-muted-foreground">
            Start the draft with the init draft button below
          </p>
        </div>
      </div>
    );
  }

  // Early return: viewing a past round (not the latest)
  const isNotLatestRound =
    isLive &&
    latestRoundPk &&
    latestRoundPk !== curDraftRoundPk &&
    !curDraftRoundChoice;

  if (isNotLatestRound) {
    return (
      <div className="flex-1 flex items-center justify-center">
        <div className="text-center">
          {timerEnabled ? (
            <TurnIndicator />
          ) : (
            <h3 className="text-xl font-bold">Not Current Round</h3>
          )}
          <p className="text-muted-foreground">
            Pick {curDraftRoundPickNumber} of {latestRound?.pick_number}
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col flex-1 min-h-0 gap-2 p-2 md:gap-4 md:p-4">
      {isLive && <TurnIndicator />}

      {/* Top Section: Pick Order + Current Team - unified card */}
      {context.mode !== 'unavailable' && (
        <Card className="p-2 md:p-4 shrink-0" data-testid="draft-round-top">
          <div className="flex flex-col lg:flex-row gap-3 md:gap-4">
            {/* Pick Order - Left side */}
            <PickOrderSection />

            {/* Divider */}
            <div className="hidden lg:block w-px bg-border" />

            {/* Current Team + Position Coverage - Right side */}
            <CurrentTeamSection />
          </div>
        </Card>
      )}

      {/* Double Pick Threshold for shuffle - more compact */}
      {isShuffle && (
        <div className="shrink-0">
          <DoublePickThreshold />
        </div>
      )}

      {context.mode === 'pinned' && <PinnedDraftTeams context={context} />}

      {/* Bottom Section: Available Players */}
      <AvailablePlayersSection />

      {context.mode === 'pinned' && <RecordedPickLog context={context} />}
    </div>
  );
});

DraftRoundView.displayName = 'DraftRoundView';

export default DraftRoundView;
