import { canCompleteEvent } from './eventCompletion';
import { EventState, type EventType } from './schemas';

export type StateActionKind =
  | 'open-signups'
  | 'start-rollcall'
  | 'open-rollcall';

export interface StateAction {
  kind: StateActionKind;
  label: string;
}

export type NextAction =
  | { kind: 'open-signups' | 'start-rollcall' | 'complete'; label: string }
  | { kind: 'open-rollcall' | 'open-tournament'; label: string; to: string };

export function stateAction(state: string): StateAction | null {
  switch (state) {
    case EventState.UPCOMING:
      return { kind: 'open-signups', label: 'Open Signups' };
    case EventState.SIGNUPS_OPEN:
      return { kind: 'start-rollcall', label: 'Start Roll Call' };
    case EventState.ROLL_CALL:
      return { kind: 'open-rollcall', label: 'Open Roll Call' };
    default:
      return null;
  }
}

export function eventNextAction(
  event: Pick<
    EventType,
    'id' | 'state' | 'tournament' | 'user_can_manage_event_staff'
  >,
): NextAction | null {
  const action = stateAction(event.state);
  if (action) {
    const { kind, label } = action;
    return kind === 'open-rollcall'
      ? { kind, label, to: `/rollcall/${event.id}` }
      : { kind, label };
  }
  if (canCompleteEvent(event, { settled: true })) {
    return { kind: 'complete', label: 'Complete' };
  }
  if (event.state === EventState.IN_PROGRESS && event.tournament != null) {
    return {
      kind: 'open-tournament',
      label: 'Open Tournament',
      to: `/tournament/${event.tournament}`,
    };
  }
  return null;
}
