import { useState } from 'react';
import { toast } from 'sonner';
import { PrimaryButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { toastSeasonError, useGenerateRound } from '../mutations';
import { useSeasonMatches } from '../queries';
import type { SeasonDetail, SeasonMatchOut } from '../schemas';

interface Props {
  season: SeasonDetail;
}

const REGULAR = { stage: 'regular' } as const;
const OPEN: readonly SeasonMatchOut['status'][] = ['scheduled', 'reported'];

/** Shown to admins of a Swiss season in its regular season while rounds remain. */
export function canGenerateNextRound(season: SeasonDetail): boolean {
  return (
    season.viewer.can_manage &&
    season.format === 'swiss' &&
    season.status === 'regular_season' &&
    season.current_round !== null &&
    season.swiss_rounds !== null &&
    season.current_round < season.swiss_rounds
  );
}

/** True while any match of the current round is still scheduled or reported. */
export function roundIncomplete(
  matches: readonly SeasonMatchOut[],
  round: number,
): boolean {
  return matches.some((m) => m.round === round && OPEN.includes(m.status));
}

/** "Generate round n+1" for Swiss seasons, through a confirm dialog. */
export function GenerateRoundButton({ season }: Props) {
  const shown = canGenerateNextRound(season);
  const { data: matches } = useSeasonMatches(
    shown ? season.pk : undefined,
    REGULAR,
  );
  const generate = useGenerateRound(season);
  const [open, setOpen] = useState(false);
  if (!shown || season.current_round === null) return null;
  const next = season.current_round + 1;
  const incomplete = !matches || roundIncomplete(matches, season.current_round);

  const confirm = async () => {
    try {
      await generate.mutateAsync(next);
      toast.success(`Round ${next} generated`);
    } catch (err) {
      toastSeasonError(err, `Could not generate round ${next}`);
    }
    setOpen(false);
  };

  return (
    <div className="flex flex-col gap-1" data-testid="season-generate-round">
      <PrimaryButton
        type="button"
        size="sm"
        className="w-fit"
        disabled={incomplete || generate.isPending}
        onClick={() => setOpen(true)}
        data-testid="season-generate-round-button"
      >
        Generate round {next}
      </PrimaryButton>
      {incomplete && matches && (
        <p className="text-xs text-muted-foreground">
          Every match of round {season.current_round} must be completed,
          forfeited or cancelled first.
        </p>
      )}
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={`Generate round ${next}?`}
        description={`Pairs teams with similar records for round ${next} of ${season.swiss_rounds}, avoiding rematches.`}
        confirmLabel={`Generate round ${next}`}
        isLoading={generate.isPending}
        closeOnConfirm={false}
        onConfirm={confirm}
        confirmTestId="season-generate-round-confirm"
        contentTestId="season-generate-round-dialog"
      />
    </div>
  );
}
