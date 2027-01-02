import type { ManagedEvent, ManagedEvents } from '../schemas';

export function managedEvent(
  overrides: Partial<ManagedEvent> = {},
): ManagedEvent {
  return {
    id: 42,
    organization: 7,
    organization_name: 'Example Org',
    name: 'Friday Inhouse',
    state: 'signups_open',
    scheduled_at: '2027-01-02T01:00:00Z',
    ends_at: null,
    signups_open_at: null,
    tournament: 88,
    signup_count: 14,
    confirmed_count: 0,
    pending_count: 3,
    is_overdue: false,
    user_can_edit: true,
    user_can_manage_event_staff: false,
    completion_awards_points: false,
    ...overrides,
  };
}

export function managedEvents(
  overrides: Partial<ManagedEvents> = {},
): ManagedEvents {
  return {
    viewer_pk: 1091,
    has_role: true,
    events: [managedEvent()],
    has_more: false,
    list_organization: 7,
    create_organizations: [{ id: 7, name: 'Example Org' }],
    ...overrides,
  };
}
