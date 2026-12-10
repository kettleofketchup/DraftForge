import type { ServerManagementConfig } from './api.generated';

export * from './api.generated';
export type ManagementState = ServerManagementConfig['state'];
export type SyncState = ServerManagementConfig['sync']['state'];
export const ACTIVE_SYNC_STATES: readonly SyncState[] = ['queued', 'running'];
