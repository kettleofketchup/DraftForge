// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { PendingReasonsBadge } from '../PendingReasonsBadge';
import { eligibilityReasonSchema, type EventSignupType } from '../schemas';

const steamMissing = eligibilityReasonSchema.parse({
  code: 'steam_id_missing',
  severity: 'needs_approval',
  rule: 'require-steam-id',
  message: 'This event requires a Steam friend ID on your profile.',
  fixes: [],
});

function signup(overrides: Partial<EventSignupType> = {}) {
  return {
    id: 7,
    status: 'pending_approval',
    unmet_requirements: ['steam_id_missing'],
    eligibility_reasons: [steamMissing],
    eligibility_checked_at: new Date(Date.now() - 5 * 60 * 1000).toISOString(),
    ...overrides,
  } as EventSignupType;
}

describe('PendingReasonsBadge', () => {
  it('summarises the stored reasons and opens them with a re-check', () => {
    const onRecheck = vi.fn();
    render(
      <PendingReasonsBadge
        signup={signup()}
        autoApprove
        onRecheck={onRecheck}
        rechecking={false}
      />,
    );
    const trigger = screen.getByTestId('signup-hold-reason-7');
    expect(trigger).toHaveTextContent('At last check: Steam friend ID missing');
    fireEvent.click(trigger);
    const panel = screen.getByTestId('pending-reasons-7');
    expect(panel).toHaveTextContent(
      'This event requires a Steam friend ID on your profile.',
    );
    expect(panel).toHaveTextContent('Updated 5 minutes ago');
    fireEvent.click(screen.getByTestId('signup-recheck-7'));
    expect(onRecheck).toHaveBeenCalledTimes(1);
  });

  it('shows which proof is missing or out of date and its age limit', () => {
    const proof = (code: string, message: string) =>
      eligibilityReasonSchema.parse({
        code,
        severity: 'needs_approval',
        rule: 'proof-required',
        message,
        fixes: [],
        params: { metrics: ['mmr'], max_age_days: 30 },
      });
    render(
      <PendingReasonsBadge
        signup={signup({
          unmet_requirements: ['proof_missing', 'proof_stale'],
          eligibility_reasons: [
            proof('proof_missing', 'Staff have not validated your MMR proof.'),
            proof(
              'proof_stale',
              'Your validated rank medal proof is older than 30 days.',
            ),
          ],
        })}
        autoApprove
        onRecheck={vi.fn()}
        rechecking={false}
      />,
    );
    const trigger = screen.getByTestId('signup-hold-reason-7');
    expect(trigger).toHaveTextContent(
      'At last check: Proof not validated, Proof out of date',
    );
    fireEvent.click(trigger);
    expect(
      screen.getByTestId('pending-reason-7-proof_missing'),
    ).toHaveTextContent(
      'Proof not validatedStaff have not validated your MMR proof.',
    );
    expect(
      screen.getByTestId('pending-reason-7-proof_stale'),
    ).toHaveTextContent(
      'Proof out of dateYour validated rank medal proof is older than 30 days.',
    );
  });

  it('says a held signup with no stored reasons only waits for staff', () => {
    render(
      <PendingReasonsBadge
        signup={signup({
          status: 'rsvp',
          unmet_requirements: [],
          eligibility_reasons: [],
          eligibility_checked_at: null,
        })}
        autoApprove={false}
        onRecheck={vi.fn()}
        rechecking={false}
      />,
    );
    fireEvent.click(screen.getByTestId('signup-hold-reason-7'));
    expect(screen.getByTestId('pending-reasons-7')).toHaveTextContent(
      'No unmet rules',
    );
  });

  it.each([
    ['an approved signup', { status: 'approved' }, true],
    ['an RSVP under auto-approval', { status: 'rsvp' }, true],
  ])('renders nothing for %s', (_label, overrides, autoApprove) => {
    const { container } = render(
      <PendingReasonsBadge
        signup={signup(overrides)}
        autoApprove={autoApprove}
        onRecheck={vi.fn()}
        rechecking={false}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});
