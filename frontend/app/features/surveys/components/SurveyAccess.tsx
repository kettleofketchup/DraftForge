import { Fragment, useEffect, type ReactNode } from 'react';
import { useLocation } from 'react-router';
import { buildDiscordLoginUrl } from '~/components/navbar/login';
import { PrimaryButton } from '~/components/ui/buttons';
import { useUserStore } from '~/store/userStore';

export function SurveyAccess({
  children,
}: {
  children: (viewerPk: number) => ReactNode;
}) {
  return (
    <div data-sentry-block>
      <SurveyAccountAccess>{children}</SurveyAccountAccess>
    </div>
  );
}

function SurveyAccountAccess({
  children,
}: {
  children: (viewerPk: number) => ReactNode;
}) {
  const hasHydrated = useUserStore((state) => state.hasHydrated);
  const status = useUserStore((state) => state.currentUserStatus);
  const viewerPk = useUserStore((state) => state.currentUser?.pk);
  const getCurrentUser = useUserStore((state) => state.getCurrentUser);
  const location = useLocation();
  useEffect(() => {
    if (hasHydrated && status === 'unknown') void getCurrentUser();
  }, [hasHydrated, status, getCurrentUser]);
  if (!hasHydrated || status !== 'resolved')
    return <p role="status">Checking your account…</p>;
  if (!viewerPk)
    return (
      <section className="flex flex-col gap-4 p-4">
        <h1 className="text-2xl font-semibold">Private surveys</h1>
        <p>Log in to view your surveys.</p>
        <PrimaryButton asChild>
          <a
            data-testid="survey-login"
            href={buildDiscordLoginUrl(
              `${location.pathname}${location.search}`,
            )}
          >
            Log in with Discord
          </a>
        </PrimaryButton>
      </section>
    );
  return <Fragment key={viewerPk}>{children(viewerPk)}</Fragment>;
}
