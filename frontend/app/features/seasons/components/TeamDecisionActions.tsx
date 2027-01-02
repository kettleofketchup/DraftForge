import { useState, type ReactNode } from 'react';
import { toast } from 'sonner';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { Label } from '~/components/ui/label';
import { Textarea } from '~/components/ui/textarea';
import { DisplayName } from '~/components/user/avatar';
import { extractApiErrorCode } from '~/lib/apiError';
import { playerAboveMmrCap, totalMmrOverBy } from '../format';
import { extractMmrCap, mmrCapErrorMessage } from '../mmrCapError';
import { toastSeasonError, useDecideTeam } from '../mutations';
import type {
  MmrCapViolationOut,
  SeasonDetail,
  SeasonTeamOut,
} from '../schemas';
import type { SeasonTeamAction } from './seasonTeamColumns';

export const DECISION_REASON_MAX = 500;

/** Statuses in which the server accepts approvals and rejections. */
const DECIDING_STATUSES: readonly SeasonDetail['status'][] = [
  'registration_open',
  'registration_closed',
];

export function overMmrCap(team: SeasonTeamOut): boolean {
  return totalMmrOverBy(team) !== null || playerAboveMmrCap(team);
}

/** The "Approve anyway" text, from the team's own MMR fields or else the server's refusal. */
export function mmrOverrideDescription(
  team: SeasonTeamOut,
  cap: MmrCapViolationOut | null = null,
): string {
  const lines: string[] = [];
  if (playerAboveMmrCap(team)) {
    const top = (team.members ?? []).find(
      (m) => m.league_mmr !== null && m.league_mmr === team.max_member_mmr,
    );
    const name = top?.user ? DisplayName(top.user) : 'A member';
    lines.push(
      `${name} has ${team.max_member_mmr} MMR, above the player cap of ${team.player_mmr_cap}.`,
    );
  }
  if (totalMmrOverBy(team) !== null) {
    lines.push(
      `${team.name} total ${team.total_mmr} MMR, above the team cap of ${team.team_mmr_total_cap}.`,
    );
  }
  if (lines.length > 0) return lines.join(' ');
  if (cap) {
    return mmrCapErrorMessage(cap, (userId) => {
      const found = (team.members ?? []).find((m) => m.user?.pk === userId);
      return found?.user ? DisplayName(found.user) : null;
    });
  }
  return `${team.name} is over an MMR cap.`;
}

export interface TeamDecisionControls {
  actions: SeasonTeamAction[];
  dialogs: ReactNode;
  pending: boolean;
}

/** Approve/Reject row actions and their confirm dialogs, for any season team table. */
export function useTeamDecisionActions(
  season: SeasonDetail,
): TeamDecisionControls {
  const decide = useDecideTeam(season);
  const [overrideTeam, setOverrideTeam] = useState<SeasonTeamOut | null>(null);
  const [overrideCap, setOverrideCap] = useState<MmrCapViolationOut | null>(
    null,
  );
  const [rejectTeam, setRejectTeam] = useState<SeasonTeamOut | null>(null);
  const [reason, setReason] = useState('');
  const canDecide = DECIDING_STATUSES.includes(season.status);

  const approve = async (team: SeasonTeamOut, override: boolean) => {
    try {
      await decide.mutateAsync({
        teamId: team.pk,
        body: {
          status: 'approved',
          reason: '',
          division_id: null,
          override_mmr_cap: override,
        },
      });
      toast.success(`${team.name} approved`);
      setOverrideTeam(null);
    } catch (err) {
      if (!override && extractApiErrorCode(err).code === 'mmr_cap_exceeded') {
        setOverrideCap(extractMmrCap(err));
        setOverrideTeam(team);
        return;
      }
      setOverrideTeam(null);
      toastSeasonError(err, 'Could not approve the team');
    }
  };

  const reject = async () => {
    if (!rejectTeam) return;
    try {
      await decide.mutateAsync({
        teamId: rejectTeam.pk,
        body: {
          status: 'rejected',
          reason: reason.trim(),
          division_id: null,
          override_mmr_cap: false,
        },
      });
      toast.success(`${rejectTeam.name} rejected`);
    } catch (err) {
      toastSeasonError(err, 'Could not reject the team');
    }
    setRejectTeam(null);
  };

  const actions: SeasonTeamAction[] = [
    {
      key: 'approve',
      label: 'Approve',
      tone: 'confirm',
      visible: (t) => canDecide && t.status === 'pending',
      onSelect: (t) => {
        setOverrideCap(null);
        if (overMmrCap(t)) setOverrideTeam(t);
        else void approve(t, false);
      },
    },
    {
      key: 'reject',
      label: 'Reject',
      destructive: true,
      visible: (t) => canDecide && t.status === 'pending',
      onSelect: (t) => {
        setReason('');
        setRejectTeam(t);
      },
    },
  ];

  const dialogs = (
    <>
      <ConfirmDialog
        open={overrideTeam !== null}
        onOpenChange={(open) => {
          if (!open) setOverrideTeam(null);
        }}
        title="Approve anyway?"
        description={
          overrideTeam ? mmrOverrideDescription(overrideTeam, overrideCap) : ''
        }
        confirmLabel="Approve anyway"
        variant="warning"
        isLoading={decide.isPending}
        closeOnConfirm={false}
        onConfirm={() =>
          overrideTeam ? approve(overrideTeam, true) : undefined
        }
        confirmTestId="season-approve-anyway"
        contentTestId="season-approve-anyway-dialog"
      />
      <ConfirmDialog
        open={rejectTeam !== null}
        onOpenChange={(open) => {
          if (!open) setRejectTeam(null);
        }}
        title={rejectTeam ? `Reject ${rejectTeam.name}?` : 'Reject team?'}
        description="The captain sees the reason. The team name becomes free again."
        confirmLabel="Reject"
        variant="destructive"
        isLoading={decide.isPending}
        closeOnConfirm={false}
        onConfirm={reject}
        confirmTestId="season-reject-confirm"
        contentTestId="season-reject-dialog"
        bodyContent={
          <div className="flex flex-col gap-2">
            <Label htmlFor="season-reject-reason">Reason (optional)</Label>
            <Textarea
              id="season-reject-reason"
              rows={3}
              maxLength={DECISION_REASON_MAX}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              data-testid="season-reject-reason"
            />
          </div>
        }
      />
    </>
  );

  return { actions, dialogs, pending: decide.isPending };
}
