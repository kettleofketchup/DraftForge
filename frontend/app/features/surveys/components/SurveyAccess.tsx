import { LockKeyhole } from 'lucide-react';
import { Fragment, useEffect, type ReactNode } from 'react';
import { useLocation } from 'react-router';
import { buildDiscordLoginUrl } from '~/components/navbar/login';
import { PrimaryButton } from '~/components/ui/buttons';
import { DiscordIcon } from '~/components/ui/icons';
import { useUserStore } from '~/store/userStore';
import { SurveyLoading, SurveyNotice, SurveyPage } from './SurveyLayout';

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
    return <SurveyLoading label="Checking your account…" />;
  if (!viewerPk)
    return (
      <SurveyPage className="max-w-md sm:pt-12">
        <SurveyNotice
          icon={<LockKeyhole />}
          title={<span className="text-2xl">Private surveys</span>}
          actions={
            <PrimaryButton asChild>
              <a
                data-testid="survey-login"
                href={buildDiscordLoginUrl(
                  `${location.pathname}${location.search}`,
                )}
              >
                <DiscordIcon />
                Log in with Discord
              </a>
            </PrimaryButton>
          }
        >
          Log in to view your surveys. Your answers stay hidden from event
          staff.
        </SurveyNotice>
      </SurveyPage>
    );
  return <Fragment key={viewerPk}>{children(viewerPk)}</Fragment>;
}
