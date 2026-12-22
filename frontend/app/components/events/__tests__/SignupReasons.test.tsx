// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import type { ReactElement } from 'react';
import { MemoryRouter } from 'react-router';
import { describe, expect, it, vi } from 'vitest';
import { SignupFeedbackDialog } from '../SignupFeedbackDialog';
import { SignupReasons } from '../SignupReasons';
import { eligibilityReasonSchema, eventEligibilitySchema } from '../schemas';
import { Wrapper } from './eventModalFixtures';

function show(ui: ReactElement) {
  return render(<MemoryRouter>{ui}</MemoryRouter>);
}

function reason(fixes: unknown[] = []) {
  return eligibilityReasonSchema.parse({
    code: 'mmr_unverified',
    severity: 'needs_approval',
    rule: 'require-mmr-verified',
    message: 'This event requires staff-verified MMR.',
    fixes,
  });
}

describe('SignupReasons', () => {
  it('renders every message and action with host links, not web mentions', () => {
    show(
      <SignupReasons
        reasons={[
          reason([
            { kind: 'open_ticket', label: 'Rank help', channel_id: '123' },
            {
              kind: 'contact_host',
              label: 'Ask an event host',
              url: '/user/3',
              discord_user_id: '223456789012345678',
            },
          ]),
          { ...reason(), code: 'other', message: 'Another requirement.' },
        ]}
      />,
    );
    expect(
      screen.getByText('This event requires staff-verified MMR.'),
    ).toBeVisible();
    expect(screen.getByText('Another requirement.')).toBeVisible();
    expect(screen.getByText('Rank help')).toBeVisible();
    expect(
      screen.getByRole('link', { name: 'Ask an event host' }),
    ).toHaveAttribute('href', '/user/3');
    expect(document.body.textContent).not.toContain('<@');
    expect(document.body.textContent).not.toContain('<#');
  });

  it('opens membership fixes: invites and Discord posts outside, org page in app', () => {
    const invite = 'https://discord.gg/abcDEF';
    const post =
      'https://discord.com/channels/876543210987654321/123456789012345678/223456789012345678';
    show(
      <SignupReasons
        reasons={[
          { ...reason([{ kind: 'join_org', url: invite }]), code: 'a' },
          {
            ...reason([
              { kind: 'join_org', url: 'https://df.example/organizations/4' },
            ]),
            code: 'b',
          },
          { ...reason([{ kind: 'sign_up_in_discord', url: post }]), code: 'c' },
          {
            ...reason([{ kind: 'join_org', url: 'https://evil.example/x' }]),
            code: 'd',
          },
        ]}
      />,
    );
    const hrefs = screen
      .getAllByRole('link')
      .map((link) => link.getAttribute('href'));
    expect(hrefs).toEqual([invite, '/organizations/4', post, '/x']);
    expect(screen.getAllByText('Join the organization')).toHaveLength(3);
    expect(screen.getByText('Sign up from Discord')).toBeVisible();
  });

  it('allows a configured Discord channel link', () => {
    const url =
      'https://discord.com/channels/876543210987654321/123456789012345678';
    show(<SignupReasons reasons={[reason([{ kind: 'open_ticket', url }])]} />);
    expect(screen.getByRole('link')).toHaveAttribute('href', url);
  });

  it('keeps site fixes in the app and ignores unsafe URLs and unknown actions', () => {
    show(
      <SignupReasons
        reasons={[
          reason([
            { kind: 'update_profile', url: 'javascript:alert(1)' },
            { kind: 'update_profile', url: '//evil.example/profile' },
            { kind: 'update_profile', url: 'https://evil.example/profile' },
            { kind: 'teleport', url: '/somewhere', label: 'Teleport' },
          ]),
        ]}
      />,
    );
    const hrefs = screen
      .queryAllByRole('link')
      .map((link) => link.getAttribute('href'));
    expect(hrefs).toEqual(['/profile']);
    expect(
      screen.getByText('This event requires staff-verified MMR.'),
    ).toBeVisible();
    expect(screen.queryByText('Teleport')).toBeNull();
  });

  it('keeps label-only host guidance and opening time', () => {
    show(
      <SignupReasons
        reasons={[
          reason([
            { kind: 'contact_host', label: 'Contact the event organizers' },
            { kind: 'wait_until', available_at: '2030-01-01T00:00:00Z' },
          ]),
        ]}
      />,
    );
    expect(screen.getByText('Contact the event organizers')).toBeVisible();
    expect(screen.getByText(/Signups open/)).toBeVisible();
  });
});

describe('SignupReasons fix kinds', () => {
  const channel =
    'https://discord.com/channels/876543210987654321/123456789012345678';
  const host = {
    pk: 3,
    username: 'host_user',
    nickname: 'Host Person',
    discordNickname: null,
    avatarUrl: null,
  };

  it('names the help channel and opens it in Discord', () => {
    show(
      <SignupReasons
        reasons={[
          reason([
            {
              kind: 'open_ticket',
              label: 'Rank help',
              url: channel,
              channel_id: '123456789012345678',
            },
          ]),
        ]}
      />,
    );
    expect(
      screen.getByTestId('signup-reason-channel-mmr_unverified'),
    ).toHaveTextContent('Rank help');
    const link = screen.getByRole('link', { name: /Open in Discord/ });
    expect(link).toHaveAttribute('href', channel);
    expect(link).toHaveAttribute('target', '_blank');
  });

  it('puts Submit proof first, then the help channel and the host', () => {
    show(
      <SignupReasons
        host={host}
        reasons={[
          {
            ...reason([
              {
                kind: 'submit_proof',
                label: 'Submit proof',
                url: 'https://df.example/profile',
              },
              {
                kind: 'open_ticket',
                label: 'Rank help',
                url: channel,
                channel_id: '123456789012345678',
              },
              { kind: 'contact_host', url: '/user/3', user_id: 3 },
            ]),
            code: 'proof_stale',
            message: 'Your validated MMR proof is older than 30 days.',
          },
        ]}
      />,
    );
    const links = screen.getAllByRole('link');
    expect(links.map((link) => link.getAttribute('href'))).toEqual([
      '/profile',
      channel,
      '/user/3',
    ]);
    expect(
      screen.getByTestId('signup-reason-action-proof_stale-submit_proof'),
    ).toHaveTextContent('Submit proof');
    expect(
      screen.getByTestId('signup-reason-channel-proof_stale'),
    ).toHaveTextContent('Rank help');
    expect(links[2]).toHaveTextContent('Ask Host Person');
  });

  it('never shows the host fallback label as the channel name', () => {
    show(
      <SignupReasons
        reasons={[
          reason([
            {
              kind: 'open_ticket',
              label: 'Ask an event host',
              url: channel,
              channel_id: '123456789012345678',
            },
          ]),
        ]}
      />,
    );
    expect(
      screen.getByTestId('signup-reason-channel-mmr_unverified'),
    ).toHaveTextContent('Help channel');
  });

  it('parses the eligibility answer with the missing profile fields', () => {
    const parsed = eventEligibilitySchema.parse({
      admissible: false,
      has_registered_steam_id: false,
      reasons: [
        {
          code: 'profile_incomplete',
          severity: 'needs_approval',
          rule: 'require-profile-complete',
          message: 'Complete your profile.',
          params: { missing: ['nickname', 'steam_id'] },
          fixes: [],
        },
      ],
    });
    expect(parsed.reasons[0].params).toEqual({
      missing: ['nickname', 'steam_id'],
    });
  });

  it('shows the event host with their avatar', () => {
    show(
      <SignupReasons
        host={host}
        reasons={[
          reason([
            {
              kind: 'contact_host',
              label: 'Ask an event host',
              url: 'https://df.example/user/3',
              user_id: 3,
            },
          ]),
        ]}
      />,
    );
    const link = screen.getByRole('link', { name: /Ask Host Person/ });
    expect(link).toHaveAttribute('href', '/user/3');
    expect(
      screen.getByTestId('signup-reason-host-avatar-mmr_unverified'),
    ).toBeInTheDocument();
  });

  it('keeps the label when the fix names someone other than the host', () => {
    show(
      <SignupReasons
        host={host}
        reasons={[
          reason([
            {
              kind: 'contact_host',
              label: 'Ask an event host',
              url: '/user/9',
              user_id: 9,
            },
          ]),
        ]}
      />,
    );
    expect(
      screen.getByRole('link', { name: 'Ask an event host' }),
    ).toHaveAttribute('href', '/user/9');
  });

  it('says when sign-ups open in relative time', () => {
    const soon = new Date(Date.now() + 3 * 60 * 60 * 1000).toISOString();
    show(
      <SignupReasons
        reasons={[
          {
            ...reason([{ kind: 'wait_until', available_at: soon }]),
            code: 'signup_window_not_open',
          },
        ]}
      />,
    );
    const when = screen.getByTestId(
      'signup-reason-action-signup_window_not_open-wait_until',
    );
    expect(when).toHaveTextContent('Sign-ups open for you in 3 hours.');
    expect(when).toHaveAttribute('title', new Date(soon).toLocaleString());
  });
});

describe('SignupFeedbackDialog', () => {
  it('shows pending approval with a Done action', () => {
    const change = vi.fn();
    render(
      <SignupFeedbackDialog
        open
        mode="pending"
        reasons={[reason()]}
        onOpenChange={change}
      />,
      { wrapper: Wrapper },
    );
    expect(screen.getByRole('dialog')).toHaveTextContent(
      'Your RSVP is pending staff approval',
    );
    fireEvent.click(screen.getByTestId('signup-feedback-done'));
    expect(change).toHaveBeenCalledWith(false);
  });

  it('shows a refusal summary and every reason', () => {
    render(
      <SignupFeedbackDialog
        open
        mode="refused"
        reasons={[reason()]}
        onOpenChange={() => {}}
      />,
      { wrapper: Wrapper },
    );
    expect(screen.getByRole('alert')).toHaveTextContent(
      "We couldn't sign you up",
    );
    expect(screen.getByTestId('signup-reason-mmr_unverified')).toBeVisible();
  });
});

describe('SignupReasons sign up as Maybe', () => {
  const restricted = () =>
    eligibilityReasonSchema.parse({
      code: 'rsvp_restricted',
      severity: 'block',
      rule: 'rsvp-restricted-maybe-only',
      message: 'Your RSVPs for this organization are limited to Maybe.',
      fixes: [{ kind: 'sign_up_maybe', label: 'Sign up as Maybe' }],
    });

  it('renders a button that signs up as Maybe', () => {
    const onSignUpMaybe = vi.fn();
    show(
      <form onSubmit={() => onSignUpMaybe('submitted')}>
        <SignupReasons reasons={[restricted()]} onSignUpMaybe={onSignUpMaybe} />
      </form>,
    );
    const button = screen.getByRole('button', { name: 'Sign up as Maybe' });
    expect(button).toHaveAttribute('type', 'button');
    fireEvent.click(button);
    expect(onSignUpMaybe).toHaveBeenCalledTimes(1);
    expect(onSignUpMaybe).not.toHaveBeenCalledWith('submitted');
  });

  it('hides the action when no Maybe handler is available', () => {
    show(<SignupReasons reasons={[restricted()]} />);
    expect(
      screen.queryByRole('button', { name: 'Sign up as Maybe' }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(
        'Your RSVPs for this organization are limited to Maybe.',
      ),
    ).toBeVisible();
  });
});
