import { ArrowRight, ChevronDown, ClipboardList, Menu } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useLocation } from 'react-router';
import { Button } from '~/components/ui/button';
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '~/components/ui/collapsible';
import { DiscordIcon } from '~/components/ui/icons';
import { ScrollArea } from '~/components/ui/scroll-area';
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '~/components/ui/sheet';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';
import { cn } from '~/lib/utils';
import { useUserStore } from '../../store/userStore';
import { PreviewLoginMenu } from '../preview/PreviewLoginMenu';
import { LazyChangelogPreview } from './changelog/LazyChangelogPreview';
import { DocsIcon } from './icons';
import { BUG_REPORT_URL, DOCS_URL, GITHUB_REPO_URL } from './links';
import { buildDiscordLoginUrl } from './login';

// Icons (duplicated from navbar.tsx - could be extracted to shared file)
const TrophyIcon = () => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    className="h-5 w-5"
    aria-hidden="true"
  >
    <path d="M6 9H4.5a2.5 2.5 0 0 1 0-5H6" />
    <path d="M18 9h1.5a2.5 2.5 0 0 0 0-5H18" />
    <path d="M4 22h16" />
    <path d="M10 14.66V17c0 .55-.47.98-.97 1.21C7.85 18.75 7 20.24 7 22" />
    <path d="M14 14.66V17c0 .55.47.98.97 1.21C16.15 18.75 17 20.24 17 22" />
    <path d="M18 2H6v7a6 6 0 0 0 12 0V2Z" />
  </svg>
);

const BuildingIcon = () => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    className="h-5 w-5"
    aria-hidden="true"
  >
    <rect width="16" height="20" x="4" y="2" rx="2" ry="2" />
    <path d="M9 22v-4h6v4" />
    <path d="M8 6h.01" />
    <path d="M16 6h.01" />
    <path d="M12 6h.01" />
    <path d="M12 10h.01" />
    <path d="M12 14h.01" />
    <path d="M16 10h.01" />
    <path d="M16 14h.01" />
    <path d="M8 10h.01" />
    <path d="M8 14h.01" />
  </svg>
);

const LeagueIcon = () => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    className="h-5 w-5"
    aria-hidden="true"
  >
    <path d="M12 2v4" />
    <path d="m6.8 15-3.5 2" />
    <path d="m20.7 17-3.5-2" />
    <path d="M6.8 9 3.3 7" />
    <path d="m20.7 7-3.5 2" />
    <circle cx="12" cy="12" r="6" />
    <path d="M12 10v4l2 1" />
  </svg>
);

const CalendarIcon = () => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    className="h-5 w-5"
    aria-hidden="true"
  >
    <path d="M8 2v4" />
    <path d="M16 2v4" />
    <rect width="18" height="18" x="3" y="4" rx="2" />
    <path d="M3 10h18" />
  </svg>
);

const AdminIcon = () => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    className="h-5 w-5"
    aria-hidden="true"
  >
    <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
    <circle cx="12" cy="12" r="3" />
  </svg>
);

const AboutIcon = () => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    className="h-5 w-5"
    aria-hidden="true"
  >
    <circle cx="12" cy="12" r="10" />
    <path d="M12 16v-4" />
    <path d="M12 8h.01" />
  </svg>
);

const GitHubIcon = () => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 24 24"
    fill="currentColor"
    className="h-5 w-5"
    aria-hidden="true"
  >
    <path d="M12 0c-6.626 0-12 5.373-12 12 0 5.302 3.438 9.8 8.207 11.387.599.111.793-.261.793-.577v-2.234c-3.338.726-4.033-1.416-4.033-1.416-.546-1.387-1.333-1.756-1.333-1.756-1.089-.745.083-.729.083-.729 1.205.084 1.839 1.237 1.839 1.237 1.07 1.834 2.807 1.304 3.492.997.107-.775.418-1.305.762-1.604-2.665-.305-5.467-1.334-5.467-5.931 0-1.311.469-2.381 1.236-3.221-.124-.303-.535-1.524.117-3.176 0 0 1.008-.322 3.301 1.23.957-.266 1.983-.399 3.003-.404 1.02.005 2.047.138 3.006.404 2.291-1.552 3.297-1.23 3.297-1.23.653 1.653.242 2.874.118 3.176.77.84 1.235 1.911 1.235 3.221 0 4.609-2.807 5.624-5.479 5.921.43.372.823 1.102.823 2.222v3.293c0 .319.192.694.801.576 4.765-1.589 8.199-6.086 8.199-11.386 0-6.627-5.373-12-12-12z" />
  </svg>
);

const BugIcon = () => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    className="h-5 w-5"
    aria-hidden="true"
  >
    <path d="m8 2 1.88 1.88" />
    <path d="M14.12 3.88 16 2" />
    <path d="M9 7.13v-1a3.003 3.003 0 1 1 6 0v1" />
    <path d="M12 20c-3.3 0-6-2.7-6-6v-3a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v3c0 3.3-2.7 6-6 6" />
    <path d="M12 20v-9" />
    <path d="M6.53 9C4.6 8.8 3 7.1 3 5" />
    <path d="M6 13H2" />
    <path d="M3 21c0-2.1 1.7-3.9 3.8-4" />
    <path d="M20.97 5c0 2.1-1.6 3.8-3.5 4" />
    <path d="M22 13h-4" />
    <path d="M17.2 17c2.1.1 3.8 1.9 3.8 4" />
  </svg>
);

const HomeIcon = () => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    className="h-5 w-5"
    aria-hidden="true"
  >
    <path d="M3 12l9-9 9 9" />
    <path d="M5 10v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V10" />
    <path d="M9 21v-6a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v6" />
  </svg>
);

interface MobileNavLinkProps {
  to?: string;
  href?: string;
  icon: React.ReactNode;
  title: string;
  subtitle?: string;
  iconClassName?: string;
  external?: boolean;
  onClick?: () => void;
  'data-testid'?: string;
}

const MOBILE_NAV_ROW_CLASS =
  'flex items-center gap-3 p-3 hover:bg-muted rounded-lg transition-colors min-h-[48px]';

const MobileNavLink: React.FC<MobileNavLinkProps> = ({
  to,
  href,
  icon,
  title,
  subtitle,
  iconClassName,
  external,
  onClick,
  'data-testid': testId,
}) => {
  const content = (
    <>
      <span className={cn('shrink-0', iconClassName)}>{icon}</span>
      <div className="flex min-w-0 flex-col">
        <span className="truncate font-medium" title={title}>
          {title}
        </span>
        {subtitle && (
          <span className="truncate text-xs text-muted-foreground">
            {subtitle}
          </span>
        )}
      </div>
    </>
  );

  if (to) {
    return (
      <Link
        to={to}
        className={MOBILE_NAV_ROW_CLASS}
        onClick={onClick}
        data-testid={testId}
      >
        {content}
      </Link>
    );
  }

  return (
    <a
      href={href}
      className={MOBILE_NAV_ROW_CLASS}
      target={external ? '_blank' : undefined}
      rel={external ? 'noopener noreferrer' : undefined}
      onClick={onClick}
      data-testid={testId}
    >
      {content}
    </a>
  );
};

export function MobileNav() {
  const { t } = useTranslation('navbar');
  const currentUser = useUserStore((state) => state.currentUser);
  const location = useLocation();
  const loggedIn = Boolean(currentUser?.username);
  // Render client-side only to avoid Radix UI hydration mismatch with special characters in IDs
  const [mounted, setMounted] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const closeNav = () => setOpen(false);

  // Return placeholder with same dimensions to prevent layout shift
  if (!mounted) {
    return <div className="md:hidden mr-1 h-10 w-10" aria-hidden="true" />;
  }

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          touch
          className="md:hidden mr-1"
          aria-label={t('aria.open_menu')}
          data-testid="mobileNavToggle"
        >
          <Menu className="h-5 w-5" />
        </Button>
      </SheetTrigger>
      <SheetContent
        side="left"
        className="w-72 bg-base-600 flex flex-col overflow-hidden"
      >
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2">
            <img
              src="/logo512.png"
              alt="DraftForge"
              className="h-8 w-8 rounded-full"
            />
            {/* eslint-disable-next-line i18next/no-literal-string */}
            <span>DraftForge</span>
          </SheetTitle>
        </SheetHeader>
        {/* Viewport padding keeps the rows' focus outline inside the scroll clip. */}
        <ScrollArea
          type="always"
          className="flex-1 min-h-0 -mr-6 pr-6 [&_[data-slot=scroll-area-viewport]>div]:!block"
          viewportProps={{ className: 'px-1' }}
        >
          <nav className="flex flex-col gap-1 mt-6 pb-6">
            {loggedIn ? (
              <MobileNavLink
                to="/profile"
                icon={<UserAvatar user={currentUser} size="md" />}
                title={DisplayName(currentUser)}
                subtitle={t('account.logged_in')}
                onClick={closeNav}
                data-testid="mobile-nav-account"
              />
            ) : (
              <MobileNavLink
                href={buildDiscordLoginUrl(
                  `${location.pathname}${location.search}`,
                )}
                icon={<DiscordIcon className="h-5 w-5" />}
                title={t('login')}
                subtitle={t('account.logged_out')}
                iconClassName="text-primary"
                data-testid="mobile-nav-login"
              />
            )}
            {loggedIn && (
              <MobileNavLink
                to="/surveys"
                icon={<ClipboardList aria-hidden="true" />}
                title={t('surveys')}
                onClick={closeNav}
                data-testid="mobile-nav-surveys"
              />
            )}
            {/* Main Navigation */}
            <div className="text-xs font-semibold text-muted-foreground uppercase tracking-wider px-3 py-2 mt-4">
              {t('section.navigation')}
            </div>
            <MobileNavLink
              to="/"
              icon={<HomeIcon />}
              title={t('home')}
              subtitle={t('nav.home_subtitle')}
              onClick={closeNav}
            />
            <MobileNavLink
              to="/about"
              icon={<AboutIcon />}
              title={t('nav.about')}
              subtitle={t('nav.about_subtitle')}
              iconClassName="text-info"
              onClick={closeNav}
            />
            <MobileNavLink
              to="/tournaments"
              icon={<TrophyIcon />}
              title={t('nav.tournaments')}
              subtitle={t('nav.tournaments_subtitle')}
              iconClassName="text-warning"
              onClick={closeNav}
            />
            <MobileNavLink
              to="/organizations"
              icon={<BuildingIcon />}
              title={t('nav.organizations')}
              subtitle={t('nav.organizations_subtitle')}
              iconClassName="text-secondary-ink"
              onClick={closeNav}
            />
            <MobileNavLink
              to="/leagues"
              icon={<LeagueIcon />}
              title={t('nav.leagues')}
              subtitle={t('nav.leagues_subtitle')}
              iconClassName="text-primary"
              onClick={closeNav}
            />
            <MobileNavLink
              to="/events"
              icon={<CalendarIcon />}
              title={t('nav.events')}
              subtitle={t('signup_here')}
              iconClassName="text-accent-ink"
              onClick={closeNav}
            />
            {currentUser?.is_staff && (
              <MobileNavLink
                href="/admin/"
                icon={<AdminIcon />}
                title={t('nav.admin')}
                subtitle={t('nav.admin_subtitle')}
                iconClassName="text-success"
                onClick={closeNav}
              />
            )}

            {/* External Links */}
            <div className="text-xs font-semibold text-muted-foreground uppercase tracking-wider px-3 py-2 mt-4">
              {t('section.resources')}
            </div>
            <MobileNavLink
              href={GITHUB_REPO_URL}
              icon={<GitHubIcon />}
              title={t('nav.github')}
              subtitle={t('nav.github_subtitle_star')}
              external
            />
            <Collapsible>
              <CollapsibleTrigger asChild>
                <button
                  type="button"
                  data-testid="mobile-nav-docs-trigger"
                  className={cn(MOBILE_NAV_ROW_CLASS, 'group w-full text-left')}
                >
                  <span className="shrink-0 text-info">
                    <DocsIcon />
                  </span>
                  <span className="flex flex-col items-start text-left">
                    <span className="font-medium">
                      {t('nav.documentation')}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {t('nav.documentation_subtitle')}
                    </span>
                  </span>
                  <ChevronDown className="size-4 ml-auto transition-transform group-data-[state=open]:rotate-180" />
                </button>
              </CollapsibleTrigger>
              <CollapsibleContent className="flex flex-col gap-2 pl-3">
                <MobileNavLink
                  href={DOCS_URL}
                  icon={<DocsIcon />}
                  iconClassName="text-info"
                  external
                  title={t('nav.docs')}
                />
                <h2 className="px-3 pt-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  {t('nav.whats_new')}
                </h2>
                <div className="px-3 min-w-0 [overflow-wrap:anywhere]">
                  <LazyChangelogPreview
                    data-testid="mobile-nav-changelog-preview"
                    onNavigate={closeNav}
                  />
                </div>
                <Link
                  data-testid="mobile-nav-changelog-full-link"
                  to="/changelog"
                  onClick={closeNav}
                  className="flex items-center gap-1 px-3 py-2 text-sm text-primary [text-decoration-line:var(--link-cue)] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {t('nav.full_changelog')}
                  <ArrowRight aria-hidden="true" className="size-3.5" />
                </Link>
              </CollapsibleContent>
            </Collapsible>
            <MobileNavLink
              href={BUG_REPORT_URL}
              icon={<BugIcon />}
              title={t('nav.report_issue')}
              subtitle={t('nav.report_issue_subtitle_improve')}
              iconClassName="text-destructive"
              external
              data-testid="mobile-nav-report-issue-link"
            />
            <PreviewLoginMenu placement="drawer" />
          </nav>
        </ScrollArea>
      </SheetContent>
    </Sheet>
  );
}
