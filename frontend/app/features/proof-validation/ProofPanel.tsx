import { toast } from 'sonner';

import type { EventSignupType } from '~/components/events/schemas';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import type { ProofMetric } from './api';
import { useSetMemberProof } from './queries';

const log = getLogger('proof-validation');

type DotaProfile = NonNullable<EventSignupType['dota_profile']>;

interface ProofRow {
  metric: Extract<ProofMetric, 'rank_medal' | 'battlecup_tier'>;
  noun: string;
  detail: string | null;
  screenshot: string | null;
  validatedAt: string | null | undefined;
}

function rows(profile: DotaProfile): ProofRow[] {
  return [
    {
      metric: 'rank_medal',
      noun: 'rank',
      detail: profile.rank_medal || null,
      screenshot: profile.rank_screenshot,
      validatedAt: profile.rank_proof_validated_at,
    },
    {
      metric: 'battlecup_tier',
      noun: 'battle cup',
      detail:
        profile.battle_cup_tier != null
          ? `Tier ${profile.battle_cup_tier}`
          : null,
      screenshot: profile.battlecup_screenshot,
      validatedAt: profile.battlecup_proof_validated_at,
    },
  ];
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}

export interface ProofPanelProps {
  orgId: number;
  eventId: number;
  userPk: number;
  profile: DotaProfile;
}

/** Staff validate a member's rank and battle cup screenshots (#505). */
export function ProofPanel({
  orgId,
  eventId,
  userPk,
  profile,
}: ProofPanelProps) {
  const mutation = useSetMemberProof(orgId, eventId);
  const shown = rows(profile).filter((row) => row.screenshot);
  if (shown.length === 0) return null;

  const submit = async (
    metric: ProofMetric,
    valid: boolean,
    noun: string,
    screenshot: string,
  ) => {
    try {
      await mutation.mutateAsync({ userPk, metric, valid, screenshot });
      toast.success(
        valid ? `Validated ${noun} proof` : `Removed ${noun} proof validation`,
      );
    } catch (err) {
      log.warn('Proof validation failed', err);
      toast.error(extractApiError(err) ?? `Failed to update ${noun} proof`);
    }
  };

  return (
    <div className="space-y-3" data-testid="proof-panel">
      {shown.map((row) => {
        return (
          <div
            key={row.metric}
            className="rounded-lg border border-border overflow-hidden"
            data-testid={`proof-${row.metric}`}
          >
            <a href={row.screenshot!} target="_blank" rel="noopener noreferrer">
              <img
                src={row.screenshot!}
                alt={`${row.noun} proof screenshot`}
                className="w-full max-h-[240px] object-contain bg-base-800"
                loading="lazy"
              />
            </a>
            <div className="flex flex-wrap items-center gap-2 p-3">
              <div className="min-w-0 flex-1 text-sm">
                <p className="font-medium capitalize">
                  {row.noun} proof{row.detail ? ` · ${row.detail}` : ''}
                </p>
                <p
                  className="text-xs text-muted-foreground"
                  data-testid={`proof-${row.metric}-status`}
                >
                  {row.validatedAt
                    ? `Validated ${formatDate(row.validatedAt)}`
                    : 'Not validated'}
                </p>
              </div>
              {row.validatedAt ? (
                <SecondaryButton
                  type="button"
                  size="sm"
                  disabled={mutation.isPending}
                  onClick={() =>
                    submit(row.metric, false, row.noun, row.screenshot!)
                  }
                  data-testid={`proof-${row.metric}-invalidate`}
                >
                  Invalidate
                </SecondaryButton>
              ) : null}
              <PrimaryButton
                type="button"
                size="sm"
                disabled={mutation.isPending}
                onClick={() =>
                  submit(row.metric, true, row.noun, row.screenshot!)
                }
                data-testid={`proof-${row.metric}-validate`}
              >
                {row.validatedAt
                  ? `Revalidate ${row.noun} proof`
                  : `Validate ${row.noun} proof`}
              </PrimaryButton>
            </div>
          </div>
        );
      })}
    </div>
  );
}
