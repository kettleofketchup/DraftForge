import { InfoDialog } from '~/components/ui/dialogs';
import { draftTeamLabel } from './pinnedTeam';
import { HeroImage, useHeroDraftPresentation } from './presentation';
import type { DraftTeam, HeroDraftRound } from './types';

interface HeroDraftHistoryModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  rounds: HeroDraftRound[];
  draftTeams: DraftTeam[];
}

function getRoundIcon(actionType: 'ban' | 'pick', state: string): string {
  if (state === 'planned') return '⏳';
  if (state === 'active') return '▶️';
  if (actionType === 'ban') return '🚫';
  return '✅';
}

export function HeroDraftHistoryModal({
  open,
  onOpenChange,
  rounds,
  draftTeams,
}: HeroDraftHistoryModalProps) {
  const { catalog } = useHeroDraftPresentation();
  const getTeamName = (draftTeamId: number): string =>
    draftTeamLabel(draftTeams.find((t) => t.id === draftTeamId)) || 'Unknown';

  const sortedRounds = [...rounds].sort(
    (a, b) => a.round_number - b.round_number,
  );

  return (
    <InfoDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Draft History"
      size="md"
      showClose={false}
    >
      {sortedRounds.length === 0 ? (
        <p className="text-center text-muted-foreground py-8">No picks yet</p>
      ) : (
        <div className="space-y-2">
          {sortedRounds.map((round) => {
            const heroId = round.hero_id;
            const hero = heroId ? catalog.getHero(heroId) : undefined;
            const heroName = heroId ? (hero?.name ?? 'Unknown Hero') : '—';
            const isCompleted = round.state === 'completed';
            const isActive = round.state === 'active';

            return (
              <div
                key={round.id}
                className={`flex items-center gap-3 p-2 rounded-lg ${
                  isActive
                    ? 'bg-turn/20 border border-turn/50'
                    : isCompleted
                      ? 'bg-muted/50'
                      : 'bg-muted/20 opacity-50'
                }`}
              >
                <span className="text-lg w-6 text-center">
                  {getRoundIcon(round.action_type, round.state)}
                </span>
                <div className="flex items-center gap-2 flex-1 min-w-0">
                  {heroId ? (
                    <HeroImage
                      hero={hero}
                      size="icon"
                      decorative
                      className="size-8 shrink-0 rounded text-[7px]"
                    />
                  ) : null}
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium truncate">
                      {round.action_type === 'ban' ? 'Ban' : 'Pick'}{' '}
                      {round.round_number}: {heroName}
                    </p>
                    <p className="text-xs text-muted-foreground truncate">
                      {getTeamName(round.draft_team)}
                    </p>
                  </div>
                </div>
                <span
                  className={`text-xs px-2 py-0.5 rounded ${
                    round.action_type === 'ban'
                      ? 'bg-ban/20 text-ban-ink'
                      : 'bg-pick/20 text-pick'
                  }`}
                >
                  {round.action_type}
                </span>
              </div>
            );
          })}
        </div>
      )}
    </InfoDialog>
  );
}
