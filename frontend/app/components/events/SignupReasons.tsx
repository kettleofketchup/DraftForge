import { ExternalLink, MessageSquare } from 'lucide-react';
import { Link } from 'react-router';

import { formatRelative } from '~/components/discord/timestamps';
import { SecondaryButton } from '~/components/ui/buttons';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';

import type { EligibilityReason, EventStaffUser, FixAction } from './schemas';

const DEFAULT_LABELS: Record<string, string> = {
  update_profile: 'Update your profile',
  link_steam: 'Add your Steam ID',
  open_ticket: 'Open help channel',
  contact_host: 'Ask an event host',
  view_event: 'Manage your RSVP',
  sign_up_maybe: 'Sign up as Maybe',
  join_org: 'Join the organization',
  sign_up_in_discord: 'Sign up from Discord',
  log_in: 'Log in with Discord',
  submit_proof: 'Submit proof',
};

const IN_APP_KINDS = new Set([
  'update_profile',
  'link_steam',
  'contact_host',
  'view_event',
  'join_org',
  'log_in',
  'submit_proof',
]);

const DISCORD_CHANNEL =
  /^https:\/\/discord\.com\/channels\/\d{17,20}\/\d{17,20}$/;

/** Discord destinations a fix may open in a new tab. */
const DISCORD_LINKS: Record<string, RegExp> = {
  open_ticket: DISCORD_CHANNEL,
  join_org:
    /^https:\/\/(discord\.gg|discord\.com\/invite)\/[A-Za-z0-9-]{2,32}\/?$/,
  sign_up_in_discord:
    /^https:\/\/discord\.com\/channels\/\d{17,20}(\/\d{17,20}){0,2}$/,
};

/** Site fixes always open as an in-app path, whatever host the backend used. */
function inAppPath(url: string): string | null {
  if (url.startsWith('/') && !url.startsWith('//')) return url;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:')
      return null;
    return `${parsed.pathname}${parsed.search}`;
  } catch {
    return null;
  }
}

function label(fix: FixAction): string {
  return fix.label || DEFAULT_LABELS[fix.kind] || 'Get help';
}

/** The host fallback shares the default label, so a channel never reuses it. */
function channelLabel(fix: FixAction): string {
  return fix.label && fix.label !== DEFAULT_LABELS.contact_host
    ? fix.label
    : 'Help channel';
}

function OpeningTime({
  code,
  at,
  testId,
}: {
  code: string;
  at: string;
  testId: string;
}) {
  const when = new Date(at);
  if (Number.isNaN(when.getTime())) return null;
  const relative = formatRelative(when, new Date(), 'en');
  return (
    <p
      data-testid={testId}
      className="text-sm text-muted-foreground"
      title={when.toLocaleString()}
    >
      {code === 'signup_window_not_open'
        ? `Sign-ups open for you ${relative}.`
        : `Signups open ${relative}.`}
    </p>
  );
}

function HelpChannel({
  code,
  fix,
  testId,
}: {
  code: string;
  fix: FixAction;
  testId: string;
}) {
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <span
        data-testid={`signup-reason-channel-${code}`}
        className="inline-flex items-center gap-1.5 text-sm text-foreground"
      >
        <MessageSquare className="size-4 text-primary" aria-hidden />
        {channelLabel(fix)}
      </span>
      <SecondaryButton asChild size="sm" data-testid={testId}>
        <a
          href={fix.url ?? undefined}
          target="_blank"
          rel="noopener noreferrer"
        >
          Open in Discord
          <ExternalLink className="size-3" />
        </a>
      </SecondaryButton>
    </span>
  );
}

function FixAction({
  code,
  fix,
  host,
  onSignUpMaybe,
}: {
  code: string;
  fix: FixAction;
  host?: EventStaffUser | null;
  onSignUpMaybe?: () => void;
}) {
  const testId = `signup-reason-action-${code}-${fix.kind}`;
  if (fix.kind === 'sign_up_maybe') {
    if (!onSignUpMaybe) return null;
    return (
      <SecondaryButton
        type="button"
        size="sm"
        data-testid={testId}
        onClick={onSignUpMaybe}
      >
        {label(fix)}
      </SecondaryButton>
    );
  }
  if (fix.kind === 'wait_until') {
    if (!fix.available_at) return null;
    return <OpeningTime code={code} at={fix.available_at} testId={testId} />;
  }
  if (!(fix.kind in DEFAULT_LABELS)) return null;
  if (
    fix.kind === 'open_ticket' &&
    fix.url &&
    DISCORD_LINKS.open_ticket.test(fix.url)
  ) {
    return <HelpChannel code={code} fix={fix} testId={testId} />;
  }
  if (fix.url && DISCORD_LINKS[fix.kind]?.test(fix.url)) {
    return (
      <SecondaryButton asChild size="sm" data-testid={testId}>
        <a href={fix.url} target="_blank" rel="noopener noreferrer">
          {label(fix)}
          <ExternalLink className="size-3" />
        </a>
      </SecondaryButton>
    );
  }
  const path =
    IN_APP_KINDS.has(fix.kind) && fix.url ? inAppPath(fix.url) : null;
  const isHost =
    fix.kind === 'contact_host' && host != null && host.pk === fix.user_id;
  if (path && isHost) {
    return (
      <SecondaryButton asChild size="sm" data-testid={testId}>
        <Link to={path}>
          <UserAvatar
            user={host}
            size="tiny"
            data-testid={`signup-reason-host-avatar-${code}`}
          />
          Ask {DisplayName(host)}
        </Link>
      </SecondaryButton>
    );
  }
  if (path) {
    return (
      <SecondaryButton asChild size="sm" data-testid={testId}>
        <Link to={path}>{label(fix)}</Link>
      </SecondaryButton>
    );
  }
  return (
    <p data-testid={testId} className="text-sm text-muted-foreground">
      {label(fix)}
    </p>
  );
}

/** Each unmet requirement with the steps that resolve it. */
export function SignupReasons({
  reasons,
  host,
  onSignUpMaybe,
}: {
  reasons: readonly EligibilityReason[];
  /** The event's host, shown with their avatar when a fix names them. */
  host?: EventStaffUser | null;
  /** Offered when a restriction allows only a Maybe signup. */
  onSignUpMaybe?: () => void;
}) {
  return (
    <ul className="flex flex-col gap-3" data-testid="signup-reasons">
      {reasons.map((reason, index) => (
        <li
          key={`${reason.code}-${index}`}
          data-testid={`signup-reason-${reason.code}`}
          className="flex flex-col gap-2 rounded-md border border-border bg-base-200/40 p-3"
        >
          <p className="text-sm text-foreground">{reason.message}</p>
          {reason.fixes.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              {reason.fixes.map((fix, fixIndex) => (
                <FixAction
                  key={`${fix.kind}-${fixIndex}`}
                  code={reason.code}
                  fix={fix}
                  host={host}
                  onSignUpMaybe={onSignUpMaybe}
                />
              ))}
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}
