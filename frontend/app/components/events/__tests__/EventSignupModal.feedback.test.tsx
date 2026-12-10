// @vitest-environment jsdom
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SignupAdmissionError } from '~/components/api/eventsAPI';
import { GAME_TYPE } from '~/components/game/constants';
import { EventSignupModal } from '../EventSignupModal';
import { eligibilityReasonSchema, type EventType } from '../schemas';
import { event, Wrapper } from './eventModalFixtures';

const m = vi.hoisted(() => ({
  mutateAsync: vi.fn(),
  isPending: false,
}));

vi.mock('~/hooks/useEvent', () => ({
  useSignupMutation: () => ({
    mutateAsync: m.mutateAsync,
    isPending: m.isPending,
    error: null,
  }),
}));

const reason = eligibilityReasonSchema.parse({
  code: 'steam_id_missing',
  severity: 'block',
  rule: 'require-steam',
  message: 'Add your Steam ID to your profile.',
  fixes: [{ kind: 'link_steam', url: '/edit-profile' }],
});

const plainEvent: EventType = {
  ...event,
  game_type: GAME_TYPE.DEADLOCK,
  require_steam_id: false,
};

function Frame({ children }: { children: ReactNode }) {
  return (
    <MemoryRouter>
      <Wrapper>{children}</Wrapper>
    </MemoryRouter>
  );
}

function renderModal(
  props: Partial<{ intent: 'rsvp' | 'tentative'; event: EventType }> = {},
) {
  const onOpenChange = vi.fn();
  const view = render(
    <EventSignupModal
      event={props.event ?? plainEvent}
      intent={props.intent ?? 'rsvp'}
      profile={null}
      steamAccountId={null}
      open
      onOpenChange={onOpenChange}
    />,
    { wrapper: Frame },
  );
  const rerender = (next: Partial<{ intent: 'rsvp' | 'tentative' }>) =>
    view.rerender(
      <EventSignupModal
        event={plainEvent}
        intent={next.intent ?? 'rsvp'}
        profile={null}
        steamAccountId={null}
        open
        onOpenChange={onOpenChange}
      />,
    );
  return { onOpenChange, rerender };
}

async function submit() {
  await waitFor(() =>
    expect(screen.getByTestId('event-signup-submit-btn')).toBeEnabled(),
  );
  await act(async () => {
    fireEvent.click(screen.getByTestId('event-signup-submit-btn'));
  });
}

beforeEach(() => {
  m.mutateAsync.mockReset();
  m.isPending = false;
});

describe('EventSignupModal actionable feedback', () => {
  it('keeps the modal open and focuses every refusal reason', async () => {
    m.mutateAsync.mockRejectedValue(
      new SignupAdmissionError({ error: 'No', reasons: [reason] }, 400),
    );
    const { onOpenChange } = renderModal();
    await submit();
    const summary = await screen.findByTestId('signup-refusal-summary');
    expect(summary).toHaveAttribute('role', 'alert');
    await waitFor(() => expect(summary).toHaveFocus());
    expect(summary).toHaveTextContent("We couldn't sign you up");
    expect(summary).toHaveTextContent('Add your Steam ID to your profile.');
    expect(
      screen.getByTestId('signup-reason-action-steam_id_missing-link_steam'),
    ).toHaveAttribute('href', '/edit-profile');
    expect(screen.queryByTestId('event-signup-error')).toBeNull();
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it('clears the refusal on a corrected retry that succeeds', async () => {
    m.mutateAsync
      .mockRejectedValueOnce(
        new SignupAdmissionError({ error: 'No', reasons: [reason] }, 400),
      )
      .mockResolvedValueOnce({ id: 1, status: 'approved' });
    const { onOpenChange } = renderModal();
    await submit();
    await screen.findByTestId('signup-refusal-summary');
    await submit();
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(screen.queryByTestId('signup-refusal-summary')).toBeNull();
  });

  it('drops a late refusal after the intent changes', async () => {
    let reject: (err: unknown) => void = () => {};
    m.mutateAsync.mockImplementation(
      () =>
        new Promise((_resolve, rej) => {
          reject = rej;
        }),
    );
    const { rerender } = renderModal();
    await submit();
    expect(m.mutateAsync).toHaveBeenCalledOnce();
    rerender({ intent: 'tentative' });
    await act(async () => {
      reject(new SignupAdmissionError({ error: 'No', reasons: [reason] }, 400));
    });
    expect(screen.queryByTestId('signup-refusal-summary')).toBeNull();
  });

  it('shows pending approval reasons after a held signup', async () => {
    m.mutateAsync.mockResolvedValue({
      id: 1,
      status: 'pending_approval',
      eligibility_reasons: [reason],
    });
    const { onOpenChange } = renderModal();
    await submit();
    expect(onOpenChange).toHaveBeenCalledWith(false);
    const dialog = await screen.findByTestId('signup-feedback-dialog');
    expect(dialog).toHaveTextContent('Your RSVP is pending staff approval');
    expect(dialog).toHaveTextContent('Add your Steam ID to your profile.');
  });

  it('shows no pending dialog for an approved or tentative signup', async () => {
    m.mutateAsync.mockResolvedValue({ id: 1, status: 'tentative' });
    renderModal({ intent: 'tentative' });
    await submit();
    expect(screen.queryByTestId('signup-feedback-dialog')).toBeNull();
  });

  it('disables a second submit while a request is in flight', () => {
    m.isPending = true;
    renderModal();
    expect(screen.getByTestId('event-signup-submit-btn')).toBeDisabled();
  });
});
