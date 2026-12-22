import * as TabsPrimitive from '@radix-ui/react-tabs';
import { Building2, ChevronDown, Settings } from 'lucide-react';
import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactElement,
} from 'react';
import { NavigationSearchField } from '~/components/patterns/NavigationSearchField';
import { Badge } from '~/components/ui/badge';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '~/components/ui/sheet';
import {
  Sidebar,
  SidebarContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarProvider,
  SidebarSeparator,
} from '~/components/ui/sidebar';
import { PendingClaimsBadge } from '~/features/claims';
import { useMediaQuery } from '~/hooks/useMediaQuery';
import { cn } from '~/lib/utils';
import {
  filterOrgSections,
  filterOrgSettings,
  type OrgSectionDescriptor,
} from './orgNavigation';
import type { OrgSettingsEntry } from './tabs/orgSettings/catalog';

export interface OrgSettingsNavigation {
  entries: readonly OrgSettingsEntry[];
  onOpen(section?: string): void;
}

function SectionLabel({
  section,
  mobile = false,
}: {
  section: OrgSectionDescriptor;
  mobile?: boolean;
}): ReactElement {
  const Icon = section.icon;
  return (
    <>
      {Icon && <Icon className="size-4 shrink-0" />}
      <span className="min-w-0 flex-1 whitespace-normal break-words text-left">
        {section.label}
        {section.count !== undefined && ` (${section.count})`}
      </span>
      {section.value === 'claims' && (
        <PendingClaimsBadge
          count={section.pendingCount ?? 0}
          testId={
            mobile
              ? 'org-section-mobile-claims-pending-count'
              : 'org-tab-claims-pending-count'
          }
        />
      )}
      {section.value === 'mmr-requests' && (section.pendingCount ?? 0) > 0 && (
        <Badge
          variant="secondary"
          className="shrink-0 text-xs"
          data-testid={
            mobile
              ? 'org-section-mobile-mmr-requests-count'
              : 'org-tab-mmr-requests-count'
          }
        >
          {section.pendingCount}
        </Badge>
      )}
    </>
  );
}

export function OrgSectionNavigation({
  organizationId,
  organizationName,
  organizationLogo,
  sections,
  activeValue,
  onValueChange,
  settings,
}: {
  organizationId: number;
  organizationName: string;
  organizationLogo?: string | null;
  sections: readonly OrgSectionDescriptor[];
  activeValue: string;
  onValueChange(value: string): void;
  /** Present when the viewer can open organization settings. */
  settings?: OrgSettingsNavigation;
}): ReactElement {
  const mobile = useMediaQuery('(max-width: 767px)');
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);
  const statusId = useId();
  useEffect(() => {
    setQuery('');
    setOpen(false);
  }, [organizationId, mobile]);
  const { matches, desktopItems } = filterOrgSections(
    sections,
    query,
    activeValue,
  );
  const settingsView = settings
    ? filterOrgSettings(settings.entries, query)
    : { showEntry: false, matches: [] };
  const resultCount =
    matches.length +
    (settingsView.matches.length || (settingsView.showEntry ? 1 : 0));
  const current = sections.find((section) => section.value === activeValue);
  const currentCount =
    current?.count ??
    ((current?.pendingCount ?? 0) > 0 ? current?.pendingCount : undefined);
  const status =
    resultCount === 0
      ? `No sections match “${query.trim()}”`
      : `${resultCount} matching ${resultCount === 1 ? 'section' : 'sections'}`;
  const select = (value: string) => {
    onValueChange(value);
    if (mobile) {
      setQuery('');
      setOpen(false);
    }
  };
  const openSettings = (section?: string) => {
    settings?.onOpen(section);
    setQuery('');
    if (mobile) setOpen(false);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    if (event.key === 'Enter') {
      event.preventDefault();
      if (matches[0]) select(matches[0].value);
      else if (settingsView.matches[0])
        openSettings(settingsView.matches[0].value);
      else if (settingsView.showEntry) openSettings();
    }
    if (!mobile && event.key === 'Escape' && query) {
      event.preventDefault();
      setQuery('');
    }
  };
  const search = (
    <NavigationSearchField
      ref={searchRef}
      value={query}
      onValueChange={setQuery}
      label="Search sections"
      placeholder="Search sections"
      status={status}
      statusId={statusId}
      onKeyDown={onKeyDown}
      data-testid={`org-section-search-${mobile ? 'mobile' : 'desktop'}`}
    />
  );
  const settingsNav = settingsView.showEntry && (
    <SidebarMenu data-testid="org-settings-nav">
      <SidebarMenuItem>
        <SidebarSeparator className="mx-0 mt-4 w-full" />
        <SidebarGroupLabel>Settings</SidebarGroupLabel>
        <SidebarMenuButton
          type="button"
          className="h-auto min-h-11"
          data-testid="org-settings-button"
          onClick={() => openSettings()}
        >
          <Settings className="size-4 shrink-0" />
          <span className="min-w-0 flex-1 text-left">Org settings</span>
        </SidebarMenuButton>
        {settingsView.matches.length > 0 && (
          <SidebarMenuSub>
            {settingsView.matches.map((entry) => {
              const Icon = entry.icon;
              return (
                <SidebarMenuSubItem key={entry.value}>
                  <SidebarMenuSubButton asChild>
                    <button
                      type="button"
                      className="h-auto min-h-11 w-full py-1 text-left"
                      data-testid={`org-settings-nav-${entry.value}`}
                      onClick={() => openSettings(entry.value)}
                    >
                      {Icon && <Icon className="size-4 shrink-0" />}
                      <span className="flex min-w-0 flex-col">
                        <span className="whitespace-normal break-words">
                          {entry.label}
                        </span>
                        <span className="text-xs text-muted-foreground">
                          {entry.group}
                        </span>
                      </span>
                    </button>
                  </SidebarMenuSubButton>
                </SidebarMenuSubItem>
              );
            })}
          </SidebarMenuSub>
        )}
      </SidebarMenuItem>
    </SidebarMenu>
  );
  const empty = resultCount === 0 && (
    <p
      className="px-2 py-3 text-sm text-muted-foreground"
      data-testid="org-section-search-empty"
    >
      {status}
    </p>
  );

  if (mobile)
    return (
      <SidebarProvider keyboardShortcut={false} className="min-h-0 w-full px-4">
        <Sheet
          open={open}
          onOpenChange={(next) => {
            setQuery('');
            setOpen(next);
          }}
        >
          <SheetTrigger asChild>
            <SidebarMenuButton
              type="button"
              size="lg"
              variant="outline"
              className="h-auto min-h-12 justify-between"
              data-testid="org-section-launcher"
            >
              <span className="min-w-0 break-words">
                Sections:{' '}
                {current
                  ? `${current.label}${currentCount !== undefined ? ` (${currentCount})` : ''}`
                  : 'Choose section'}
              </span>
              <ChevronDown className="size-4 shrink-0" />
            </SidebarMenuButton>
          </SheetTrigger>
          <SheetContent
            side="left"
            className="flex w-full max-w-sm flex-col [&>button]:min-h-11 [&>button]:min-w-11"
            data-testid="org-section-drawer"
            onOpenAutoFocus={(event) => {
              event.preventDefault();
              searchRef.current?.focus();
            }}
            onEscapeKeyDown={(event) => {
              if (query) {
                event.preventDefault();
                setQuery('');
              }
            }}
          >
            <SheetHeader className="pr-10">
              <SheetTitle>Organization sections</SheetTitle>
              <SheetDescription>
                Search sections, then choose where to go.
              </SheetDescription>
            </SheetHeader>
            {search}
            <p className="text-sm text-muted-foreground" aria-hidden="true">
              {status}
            </p>
            <nav
              aria-label="Organization sections"
              className="scroll-gutter min-h-0 overflow-y-auto"
            >
              {empty}
              <SidebarMenu>
                {matches.map((section) => (
                  <SidebarMenuItem key={section.value}>
                    {section.group && (
                      <>
                        <SidebarSeparator className="mx-0 mt-4 w-full" />
                        <SidebarGroupLabel>{section.group}</SidebarGroupLabel>
                      </>
                    )}
                    <SidebarMenuButton
                      type="button"
                      className="h-auto min-h-11"
                      isActive={section.value === activeValue}
                      aria-current={
                        section.value === activeValue ? 'page' : undefined
                      }
                      data-testid={`org-section-mobile-${section.value}`}
                      onClick={() => select(section.value)}
                    >
                      <SectionLabel section={section} mobile />
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
              {settingsNav}
            </nav>
          </SheetContent>
        </Sheet>
      </SidebarProvider>
    );

  return (
    <SidebarProvider
      keyboardShortcut={false}
      className="sticky top-0 hidden h-[var(--outlet-height,calc(100dvh-4rem))] min-h-0 w-full self-start md:col-start-1 md:row-start-1 md:row-span-3 md:flex"
      data-testid="org-page-sidebar"
    >
      <Sidebar
        collapsible="none"
        className="h-full w-full border-r border-border bg-sidebar"
      >
        <SidebarHeader className="gap-4 p-4">
          <div
            className="flex min-w-0 items-center gap-3"
            data-testid="org-sidebar-identity"
          >
            {organizationLogo ? (
              <img
                src={organizationLogo}
                alt=""
                className="size-10 shrink-0 rounded-lg object-cover"
              />
            ) : (
              <div className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-base-300">
                <Building2 className="size-6 text-muted-foreground" />
              </div>
            )}
            <span className="min-w-0 break-words text-sm font-semibold">
              {organizationName}
            </span>
          </div>
          {search}
        </SidebarHeader>
        <SidebarContent className="scroll-gutter p-2">
          {empty}
          <TabsPrimitive.List aria-label="Organization sections" asChild>
            <SidebarMenu>
              {desktopItems.map((section) => (
                <SidebarMenuItem key={section.value} role="none">
                  {section.group && (
                    <div role="presentation">
                      <SidebarSeparator className="mx-0 mt-4 w-full" />
                      <SidebarGroupLabel>{section.group}</SidebarGroupLabel>
                    </div>
                  )}
                  <TabsPrimitive.Trigger value={section.value} asChild>
                    <SidebarMenuButton
                      type="button"
                      className={cn(
                        'h-auto min-h-11 [&>span:last-child]:whitespace-normal',
                        !matches.includes(section) && 'opacity-50',
                      )}
                      isActive={section.value === activeValue}
                      data-retained={!matches.includes(section)}
                      data-testid={`org-tab-${section.value}`}
                    >
                      <SectionLabel section={section} />
                    </SidebarMenuButton>
                  </TabsPrimitive.Trigger>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </TabsPrimitive.List>
          {settingsNav}
        </SidebarContent>
      </Sidebar>
    </SidebarProvider>
  );
}
