import { useCallback, useEffect } from 'react';
import { useLocation, useSearchParams } from 'react-router';

import { buildDiscordLoginUrl } from '~/components/navbar/login';
import { getLogger } from '~/lib/logger';
import { useUserStore } from '~/store/userStore';

const log = getLogger('events.onBehalfDeepLink');

/** Query param the Discord signup post's "Sign up a member" link sets. */
export const ON_BEHALF_PARAM = 'signup_for';

/**
 * `?signup_for=1` asks the event page to open the on-behalf picker. A
 * signed-out visitor is sent to Discord login and returns to the same URL.
 */
export function useOnBehalfDeepLink(): {
  requested: boolean;
  consume: () => void;
} {
  const [searchParams, setSearchParams] = useSearchParams();
  const location = useLocation();
  const currentUser = useUserStore((state) => state.currentUser);
  const hasHydrated = useUserStore((state) => state.hasHydrated);
  const status = useUserStore((state) => state.currentUserStatus);
  const requested = searchParams.has(ON_BEHALF_PARAM);

  useEffect(() => {
    if (!requested || !hasHydrated || currentUser?.pk) return;
    if (status !== 'resolved') return;
    log.info('On-behalf deep link needs login');
    window.location.replace(
      buildDiscordLoginUrl(`${location.pathname}${location.search}`),
    );
  }, [requested, hasHydrated, currentUser?.pk, status, location]);

  const consume = useCallback(() => {
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.delete(ON_BEHALF_PARAM);
        return next;
      },
      { replace: true },
    );
  }, [setSearchParams]);

  return { requested: requested && currentUser?.pk != null, consume };
}
