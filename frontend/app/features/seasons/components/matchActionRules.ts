import type { SeasonDetail, SeasonMatchOut } from '../schemas';
import type { StaffDialogKind } from './StaffMatchDialogs';

export interface StaffAction {
  kind: StaffDialogKind;
  label: string;
  testId: string;
  destructive?: boolean;
  confirm?: boolean;
}

const LIVE: readonly SeasonDetail['status'][] = ['regular_season', 'playoffs'];

/**
 * Staff actions for one match. The per-match `viewer.can_staff` flag (false for
 * conflict of interest and half-filled playoff matches) gates all of them;
 * corrections and cancels also need the season-level `can_manage`.
 */
export function staffActions(
  match: SeasonMatchOut,
  season: Pick<SeasonDetail, 'status' | 'viewer'>,
): StaffAction[] {
  if (!match.viewer.can_staff || !LIVE.includes(season.status)) return [];
  const id = (key: string) => `season-match-${key}-${match.pk}`;
  const admin = season.viewer.can_manage;
  switch (match.status) {
    case 'reported':
      return [
        {
          kind: 'confirm',
          label: 'Confirm',
          testId: id('confirm'),
          confirm: true,
        },
        {
          kind: 'reject',
          label: 'Reject report',
          testId: id('reject'),
          destructive: true,
        },
        { kind: 'result', label: 'Set result', testId: id('result') },
      ];
    case 'scheduled':
      return [
        { kind: 'result', label: 'Set result', testId: id('result') },
        { kind: 'schedule', label: 'Set time', testId: id('set-time') },
        ...(admin && match.stage === 'regular'
          ? [
              {
                kind: 'cancel' as const,
                label: 'Cancel match',
                testId: id('cancel'),
                destructive: true,
              },
            ]
          : []),
      ];
    case 'completed':
    case 'forfeit':
      return admin
        ? [{ kind: 'result', label: 'Correct result', testId: id('correct') }]
        : [];
    default:
      return [];
  }
}

export function hasMatchActions(
  match: SeasonMatchOut,
  season: Pick<SeasonDetail, 'status' | 'viewer'>,
): boolean {
  const v = match.viewer;
  return (
    v.can_report ||
    v.can_respond ||
    v.can_propose_reschedule ||
    (match.pending_reschedule !== null &&
      (v.can_respond_reschedule || v.can_withdraw_reschedule)) ||
    staffActions(match, season).length > 0
  );
}
