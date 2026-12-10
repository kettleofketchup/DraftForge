export interface DraftDispatchToken {
  draft_id: number;
  connection_generation: number;
  acceptance_generation: number;
  configuration_revision: number;
}

export class StaleDispatchError extends Error {
  constructor(reason: string) {
    super(`Draft action refused: ${reason}`);
    this.name = 'StaleDispatchError';
  }
}

export function sameDispatchToken(
  a: DraftDispatchToken,
  b: DraftDispatchToken | null,
): boolean {
  return (
    b !== null &&
    a.draft_id === b.draft_id &&
    a.connection_generation === b.connection_generation &&
    a.acceptance_generation === b.acceptance_generation &&
    a.configuration_revision === b.configuration_revision
  );
}
