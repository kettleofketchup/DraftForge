import type { MembershipSyncStatus } from '../api.generated';

export const status: MembershipSyncStatus = {
  enabled: false,
  generation: 3,
  guild_id: '123456789012345678',
  state: 'disabled',
  reason: null,
  last_attempt_at: null,
  last_success_at: null,
  next_reconcile_at: null,
  manual_reconcile_available_at: null,
  summary: {
    added: 8,
    reactivated: 1,
    deactivated: 2,
    protected: 2,
    unlinked_unchanged: 3,
    failed: 0,
  },
  run_id: null,
};
