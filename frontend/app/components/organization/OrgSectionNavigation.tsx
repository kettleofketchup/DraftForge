import * as TabsPrimitive from '@radix-ui/react-tabs';
import { ChevronDown } from 'lucide-react';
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
import { SecondaryButton } from '~/components/ui/buttons';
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
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
} from '~/components/ui/sidebar';
import { PendingClaimsBadge } from '~/features/claims';
import { useMediaQuery } from '~/hooks/useMediaQuery';
import { cn } from '~/lib/utils';
import { filterOrgSections, type OrgSectionDescriptor } from './orgNavigation';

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
  sections,
  activeValue,
  onValueChange,
}: {
  organizationId: number;
  sections: readonly OrgSectionDescriptor[];
  activeValue: string;
  onValueChange(value: string): void;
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
  const current = sections.find((section) => section.value === activeValue);
  const currentCount =
    current?.count ??
    ((current?.pendingCount ?? 0) > 0 ? current?.pendingCount : undefined);
  const status =
    matches.length === 0
      ? `No sections match “${query.trim()}”`
      : `${matches.length} matching ${matches.length === 1 ? 'section' : 'sections'}`;
  const select = (value: string) => {
    onValueChange(value);
    if (mobile) {
      setQuery('');
      setOpen(false);
    }
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    if (event.key === 'Enter') {
      event.preventDefault();
      if (matches[0]) select(matches[0].value);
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
  const empty = matches.length === 0 && (
    <p
      className="px-2 py-3 text-sm text-muted-foreground"
      data-testid="org-section-search-empty"
    >
      {status}
    </p>
  );

  if (mobile)
    return (
      <Sheet
        open={open}
        onOpenChange={(next) => {
          setQuery('');
          setOpen(next);
        }}
      >
        <SheetTrigger asChild>
          <SecondaryButton
            type="button"
            size="content"
            // eslint-disable-next-line draftforge/no-button-size-override -- Phone drawer launcher stays 44px through md, including sm.
            className="sm:min-h-11 w-full justify-between"
            data-testid="org-section-launcher"
          >
            <span className="min-w-0 break-words">
              Sections:{' '}
              {current
                ? `${current.label}${currentCount !== undefined ? ` (${currentCount})` : ''}`
                : 'Choose section'}
            </span>
            <ChevronDown className="size-4 shrink-0" />
          </SecondaryButton>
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
            className="min-h-0 overflow-y-auto"
          >
            {empty}
            <SidebarProvider keyboardShortcut={false} className="min-h-0">
              <SidebarMenu>
                {matches.map((section) => (
                  <SidebarMenuItem key={section.value}>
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
            </SidebarProvider>
          </nav>
        </SheetContent>
      </Sheet>
    );

  return (
    <SidebarProvider
      keyboardShortcut={false}
      className="min-h-0 w-full md:w-60 md:shrink-0"
    >
      <Sidebar
        collapsible="none"
        className="h-auto w-full rounded-lg border border-border bg-base-200/50"
      >
        <SidebarHeader>{search}</SidebarHeader>
        <SidebarContent className="p-2">
          {empty}
          <TabsPrimitive.List aria-label="Organization sections" asChild>
            <SidebarMenu>
              {desktopItems.map((section) => (
                <SidebarMenuItem key={section.value} role="none">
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
        </SidebarContent>
      </Sidebar>
    </SidebarProvider>
  );
}
