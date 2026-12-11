import { TriangleAlert, X } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router';
import { SecondaryButton } from '~/components/ui/buttons';
import type { UserType } from '~/components/user/types';
import { getLogger } from '~/lib/logger';
import { useUserStore } from '~/store/userStore';
import { profileEditUrl } from './friendId';

const log = getLogger('user.friendIdBanner');

export type FriendIdBannerKind = 'missing' | 'not_found';

export function friendIdBanner(
  user: UserType | null | undefined,
): FriendIdBannerKind | null {
  if (!user?.pk) return null;
  if (user.steam_account_id == null) return 'missing';
  if (user.steam_account_verified) return null;
  if (user.steam_account_not_found) return 'not_found';
  return null;
}

function dismissKey(pk: number, kind: FriendIdBannerKind): string {
  return `df:friend-id-banner-dismissed:${pk}:${kind}`;
}

function readDismissed(key: string): boolean {
  try {
    return window.sessionStorage.getItem(key) === '1';
  } catch {
    return false;
  }
}

function writeDismissed(key: string): void {
  try {
    window.sessionStorage.setItem(key, '1');
  } catch (err) {
    log.debug('friend_id_banner_dismiss_not_stored', { error: String(err) });
  }
}

export function FriendIdBanner() {
  const user = useUserStore((s) => s.currentUser);
  const status = useUserStore((s) => s.currentUserStatus);
  const [dismissed, setDismissed] = useState<ReadonlySet<string>>(new Set());

  if (status !== 'resolved') return null;
  const kind = friendIdBanner(user);
  if (!kind || !user?.pk) return null;
  const key = dismissKey(user.pk, kind);
  if (dismissed.has(key) || readDismissed(key)) return null;

  const message =
    kind === 'missing'
      ? 'Add your Steam Friend ID so organizers can invite you to lobbies.'
      : `Steam couldn't find Friend ID ${user.steam_account_id}. Please check and update it.`;

  const dismiss = () => {
    writeDismissed(key);
    setDismissed((prev) => new Set(prev).add(key));
  };

  return (
    <div
      role="status"
      data-testid="friend-id-banner"
      className="flex w-full min-w-0 shrink-0 items-center gap-2 border-b border-warning/40 bg-warning/10 px-2 py-1.5 text-sm text-foreground sm:px-4"
    >
      <TriangleAlert className="size-4 shrink-0 text-warning" />
      <span className="min-w-0 flex-1">{message}</span>
      <SecondaryButton size="sm" className="shrink-0" asChild>
        <Link
          to={profileEditUrl(user.pk)}
          data-testid="friend-id-banner-update"
        >
          Update Friend ID
        </Link>
      </SecondaryButton>
      <SecondaryButton
        size="icon-sm"
        className="shrink-0"
        aria-label="Dismiss"
        data-testid="friend-id-banner-dismiss"
        onClick={dismiss}
      >
        <X className="size-4" />
      </SecondaryButton>
    </div>
  );
}
