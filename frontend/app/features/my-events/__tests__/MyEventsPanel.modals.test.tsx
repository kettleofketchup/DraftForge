// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError, type AxiosResponse } from 'axios';
import { I18nextProvider } from 'react-i18next';
import { MemoryRouter } from 'react-router';
import { toast } from 'sonner';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getEvent } from '~/components/api/api';
import { baseEvent } from '~/components/events/__tests__/readyCheckModalFixtures';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { UserType } from '~/components/user/types';
import { createI18nInstance } from '~/i18n/config';
import { useUserStore } from '~/store/userStore';
import { getManagedEvents } from '../api';
import { MyEventsPanel } from '../MyEventsPanel';
import { managedEventsKey } from '../queries';
import type { ManagedEvents } from '../schemas';
import { managedEvent, managedEvents } from './fixtures';

type EditModule = typeof import('~/components/events/EditEventModal');
type CreateModule = typeof import('~/components/events/CreateEventModal');

const forms = vi.hoisted(() => ({
  loaded: [] as string[],
  realEdit: null as unknown,
  editEvent: undefined as unknown,
}));

vi.mock('~/components/events/EditEventModal', () => {
  forms.loaded.push('edit');
  const EditEventModal: EditModule['EditEventModal'] = (props) => {
    forms.editEvent = props.event;
    const RealModal = forms.realEdit as EditModule['EditEventModal'] | null;
    if (RealModal) return <RealModal {...props} />;
    return (
      <div role="dialog" data-testid="edit-form">
        {props.event?.name}
        <button type="button" onClick={() => props.onOpenChange(false)}>
          Close form
        </button>
      </div>
    );
  };
  return { EditEventModal };
});
vi.mock('~/components/events/CreateEventModal', () => {
  forms.loaded.push('create');
  const CreateEventModal: CreateModule['CreateEventModal'] = (props) => (
    <div role="dialog" data-testid="create-form">
      Organization {props.organizationId}
      <button type="button" onClick={() => props.onOpenChange(false)}>
        Close form
      </button>
    </div>
  );
  return { CreateEventModal };
});
vi.mock('~/components/league/LeagueCombobox', () => ({
  LeagueCombobox: () => null,
}));
vi.mock('../api', () => ({ getManagedEvents: vi.fn() }));
vi.mock('~/components/api/axios', () => {
  const offline = () => Promise.reject(new Error('offline'));
  return {
    default: { get: offline, post: offline, patch: offline, put: offline },
  };
});
vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  getEvent: vi.fn(),
}));
vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

const VIEWER = 1091;
const fetchMock = vi.mocked(getManagedEvents);
const getMock = vi.mocked(getEvent);
const i18n = createI18nInstance('en');

const friday = managedEvent();
const winter = managedEvent({ id: 43, name: 'Winter Cup' });
const organizations = [
  { id: 7, name: 'Example Org' },
  { id: 8, name: 'Second Org' },
  { id: 9, name: 'Third Org' },
];

type FullEvent = Awaited<ReturnType<typeof getEvent>>;

function full(id: number, name: string): FullEvent {
  return {
    ...baseEvent,
    id,
    name,
    manage_viewer_pk: VIEWER,
  } as unknown as FullEvent;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

async function renderPanel(overrides: Partial<ManagedEvents> = {}) {
  fetchMock.mockResolvedValue(managedEvents(overrides));
  const client = new QueryClient({
    defaultOptions: { queries: { staleTime: 30_000, retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <I18nextProvider i18n={i18n}>
        <TooltipProvider>
          <MemoryRouter>
            <MyEventsPanel />
          </MemoryRouter>
        </TooltipProvider>
      </I18nextProvider>
    </QueryClientProvider>,
  );
  await screen.findByTestId('my-events-panel');
  fetchMock.mockClear();
  return {
    client,
    refetchTo: (next: Partial<ManagedEvents>) =>
      act(async () => {
        client.setQueryData(managedEventsKey(VIEWER), managedEvents(next));
        await new Promise((resolve) => setTimeout(resolve, 20));
      }),
  };
}

const edit = (id = 42) => screen.getByTestId(`my-events-edit-${id}`);
const create = () => screen.getByTestId('my-events-create');
const settle = () =>
  act(() => new Promise((resolve) => setTimeout(resolve, 20)));

beforeEach(() => {
  vi.resetAllMocks();
  forms.realEdit = null;
  forms.editEvent = undefined;
  useUserStore.setState({
    currentUser: {
      pk: VIEWER,
      username: 'organizer',
      staff_organization_ids: [7],
    } as UserType,
    currentUserStatus: 'resolved',
  });
});

afterEach(cleanup);

// Modules load once per file, so this has to run first.
it('loads each form on its first press, without waiting for the event', async () => {
  const { refetchTo } = await renderPanel();
  await settle();
  expect(forms.loaded).toEqual([]);
  const request = deferred<FullEvent>();
  getMock.mockReturnValue(request.promise);

  await userEvent.click(edit());
  await waitFor(() => expect(forms.loaded).toEqual(['edit']));
  expect(screen.queryByTestId('edit-form')).toBeNull();
  await act(async () => request.resolve(full(42, 'Friday Inhouse')));
  await screen.findByTestId('edit-form');
  await userEvent.click(screen.getByRole('button', { name: 'Close form' }));

  await refetchTo({ events: [] });
  expect(forms.loaded).toEqual(['edit']);
  await userEvent.click(create());
  await screen.findByTestId('create-form');
  expect(forms.loaded).toEqual(['edit', 'create']);
});

describe('Edit', () => {
  it('names the event, and is absent without permission', async () => {
    await renderPanel({
      events: [friday, { ...winter, user_can_edit: false }],
    });
    expect(screen.getByRole('button', { name: 'Edit Friday Inhouse' })).toBe(
      edit(),
    );
    expect(screen.queryByTestId('my-events-edit-43')).toBeNull();
  });

  it('opens with a fresh copy even when a cached one is not stale', async () => {
    const { client } = await renderPanel();
    client.setQueryData(['event', 42], full(42, 'Cached'));
    const fresh = full(42, 'Fresh');
    getMock.mockResolvedValue(fresh);

    await userEvent.click(edit());

    expect(await screen.findByTestId('edit-form')).toHaveTextContent('Fresh');
    expect(getMock).toHaveBeenCalledExactlyOnceWith(42);
  });

  it('drops manage flags computed for another viewer', async () => {
    await renderPanel();
    getMock.mockResolvedValue({
      ...full(42, 'Friday Inhouse'),
      user_can_manage: true,
      manage_viewer_pk: 5,
    });
    await userEvent.click(edit());
    await screen.findByTestId('edit-form');
    expect(forms.editEvent).toMatchObject({ user_can_manage: false });
  });

  it('keeps the same object while open', async () => {
    const { client } = await renderPanel();
    getMock.mockResolvedValue(full(42, 'Friday Inhouse'));
    await userEvent.click(edit());
    await screen.findByTestId('edit-form');
    const opened = forms.editEvent;

    act(() => {
      client.setQueryData(['event', 42], full(42, 'Changed elsewhere'));
    });
    await settle();

    expect(opened).toBeTruthy();
    expect(forms.editEvent).toBe(opened);
  });

  it('keeps a typed name through a cache update', async () => {
    const real = await vi.importActual<EditModule>(
      '~/components/events/EditEventModal',
    );
    forms.realEdit = real.EditEventModal;
    const { client, refetchTo } = await renderPanel();
    getMock.mockResolvedValue(full(42, 'Friday Inhouse'));
    await userEvent.click(edit());
    const input = await screen.findByTestId('edit-event-name-input');
    fireEvent.change(input, { target: { value: 'Typed name' } });

    act(() => {
      client.setQueryData(['event', 42], full(42, 'Changed elsewhere'));
    });
    await refetchTo({ events: [winter] });

    expect(screen.getByTestId('edit-event-name-input')).toHaveValue(
      'Typed name',
    );
  }, 20_000);

  it('opens only the last event pressed', async () => {
    await renderPanel({ events: [friday, winter] });
    const first = deferred<FullEvent>();
    const last = deferred<FullEvent>();
    getMock.mockImplementation((id) =>
      id === 42 ? first.promise : last.promise,
    );
    await userEvent.click(edit(42));
    await userEvent.click(edit(43));

    await act(async () => last.resolve(full(43, 'Winter Cup')));
    await act(async () => first.resolve(full(42, 'Friday Inhouse')));
    await settle();

    expect(screen.getAllByTestId('edit-form')).toHaveLength(1);
    expect(screen.getByTestId('edit-form')).toHaveTextContent('Winter Cup');
  });

  it('says nothing when an abandoned load fails', async () => {
    await renderPanel({ events: [friday, winter] });
    const first = deferred<FullEvent>();
    getMock.mockImplementation((id) =>
      id === 42 ? first.promise : Promise.resolve(full(43, 'Winter Cup')),
    );
    await userEvent.click(edit(42));
    await userEvent.click(edit(43));
    await screen.findByTestId('edit-form');
    await act(async () => first.reject(new Error('offline')));
    await settle();
    expect(toast.error).not.toHaveBeenCalled();
    expect(screen.getByTestId('edit-form')).toHaveTextContent('Winter Cup');
  });

  it('does not open over a confirmation opened meanwhile', async () => {
    await renderPanel();
    const request = deferred<FullEvent>();
    getMock.mockReturnValue(request.promise);
    await userEvent.click(edit());
    await userEvent.click(screen.getByTestId('my-events-next-42'));
    await act(async () => request.resolve(full(42, 'Friday Inhouse')));
    await settle();
    expect(screen.getByRole('alertdialog')).toBeVisible();
    expect(screen.queryByTestId('edit-form')).toBeNull();
  });

  it('ignores presses on a row that is loading, and keeps its focus', async () => {
    await renderPanel();
    const request = deferred<FullEvent>();
    getMock.mockReturnValue(request.promise);

    act(() => {
      edit().click();
      edit().click();
    });
    await userEvent.click(edit());

    expect(edit()).toHaveAttribute('aria-disabled', 'true');
    expect(edit()).toBeEnabled();
    expect(edit()).toHaveFocus();
    await act(async () => request.resolve(full(42, 'Friday Inhouse')));
    await screen.findByTestId('edit-form');
    expect(getMock).toHaveBeenCalledTimes(1);
    expect(edit()).not.toHaveAttribute('aria-disabled', 'true');
  });

  it('reports an event deleted elsewhere and refetches the list', async () => {
    await renderPanel();
    getMock.mockRejectedValue(
      new AxiosError('failed', undefined, undefined, undefined, {
        status: 404,
      } as AxiosResponse),
    );

    await userEvent.click(edit());

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledExactlyOnceWith(
        "Couldn't load the event.",
      ),
    );
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId('edit-form')).toBeNull();
    expect(edit()).not.toHaveAttribute('aria-disabled', 'true');
  });

  it('returns focus to its button', async () => {
    await renderPanel({ events: [friday, winter] });
    getMock.mockResolvedValue(full(43, 'Winter Cup'));
    await userEvent.click(edit(43));
    await screen.findByTestId('edit-form');
    await userEvent.click(screen.getByRole('button', { name: 'Close form' }));
    await waitFor(() => expect(edit(43)).toHaveFocus());
    expect(screen.queryByTestId('edit-form')).toBeNull();
  });
});

describe('Create', () => {
  it('opens at once with a single organization', async () => {
    await renderPanel({ events: [] });
    await userEvent.click(screen.getByRole('button', { name: 'Create Event' }));
    expect(await screen.findByTestId('create-form')).toHaveTextContent(
      'Organization 7',
    );
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('asks which organization when there are several', async () => {
    await renderPanel({ events: [], create_organizations: organizations });
    await userEvent.click(create());
    expect(
      within(await screen.findByRole('menu'))
        .getAllByRole('menuitem')
        .map((item) => item.textContent),
    ).toEqual(['Example Org', 'Second Org', 'Third Org']);

    await userEvent.click(screen.getByTestId('my-events-create-org-8'));
    expect(await screen.findByTestId('create-form')).toHaveTextContent(
      'Organization 8',
    );

    fireEvent.click(screen.getByText('Close form'));
    await waitFor(() => expect(create()).toHaveFocus());
  });

  it('is absent when the viewer can create nowhere', async () => {
    await renderPanel({ events: [], create_organizations: [] });
    expect(screen.queryByTestId('my-events-create')).toBeNull();
  });

  it.each([
    ['events are listed', { events: [friday] }],
    ['more events are on the way', { events: [], has_more: true }],
  ])('is absent while %s', async (_, overrides) => {
    await renderPanel(overrides);
    expect(screen.queryByTestId('my-events-create')).toBeNull();
  });

  it('outlives the empty state, then focuses the heading', async () => {
    const { refetchTo } = await renderPanel({ events: [] });
    await userEvent.click(create());
    const form = await screen.findByTestId('create-form');

    await refetchTo({ events: [friday] });
    expect(screen.getByTestId('my-events-row-42')).toBeInTheDocument();
    expect(screen.getByTestId('create-form')).toBe(form);

    await userEvent.click(screen.getByRole('button', { name: 'Close form' }));
    await waitFor(() =>
      expect(screen.getByTestId('my-events-heading')).toHaveFocus(),
    );
  });
});
