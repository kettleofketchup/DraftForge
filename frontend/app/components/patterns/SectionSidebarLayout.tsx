import * as TabsPrimitive from '@radix-ui/react-tabs';
import { Menu } from 'lucide-react';
import * as React from 'react';
import {
  InvalidDot,
  SectionStatusMark,
  type FormTabItem,
} from '~/components/patterns/FormTabsList';
import { Button } from '~/components/ui/button';
import { Kbd } from '~/components/ui/kbd';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetTitle,
  SheetTrigger,
} from '~/components/ui/sheet';
import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
} from '~/components/ui/sidebar';
import { Tabs, TabsContent } from '~/components/ui/tabs';
import { useMediaQuery } from '~/hooks/useMediaQuery';
import { cn } from '~/lib/utils';
import { NavigationSearchField } from './NavigationSearchField';
import {
  matchesSearch as matches,
  searchTerms as terms,
} from './navigationSearch';

export interface SettingsFieldInfo {
  label: string;
  description?: string;
  /** Search terms that appear in neither the label nor the description. */
  keywords?: readonly string[];
}

export interface SettingsSection<
  V extends string = string,
> extends FormTabItem {
  value: V;
  content: React.ReactNode;
  /** Extra search terms, for settings a search can't read from the page. */
  keywords?: string[];
  /** Sidebar heading this section sits under; groups keep first-appearance order. */
  group?: string;
  /** Mount on first visit, then stay mounted. */
  lazy?: boolean;
  /**
   * `active` mounts only while selected, `visited` from first visit on,
   * `always` from the start. Omitted: `visited` when `lazy`, else `always`.
   */
  mountPolicy?: 'active' | 'visited' | 'always';
  /**
   * Form fields this section renders, by field name. Search finds them before
   * a lazy section is visited and inside collapsed blocks that declare them
   * with `data-fields="a b"`; rendered rows are found by `data-field`.
   */
  fields?: Readonly<Record<string, SettingsFieldInfo>>;
}

export interface SettingsDialogHandle<V extends string = string> {
  selectSection: (value: V) => void;
  /** Clears search, then reveals `field` in its owning section, else `fallbackSection`. */
  revealField: (field: string, fallbackSection: V) => void;
  /**
   * The section that renders `field` (or a collapsed block holding it), else its
   * registered section. `within` limits the lookup to those section values, for
   * field names that several forms share.
   */
  sectionOfField: (field: string, within?: readonly string[]) => V | undefined;
}

interface SearchHit<V extends string> {
  key: string;
  section: V;
  label: string;
  /** A rendered label/heading, or the collapsed block that holds `field`. */
  el?: HTMLElement;
  field?: string;
}

const SEARCHABLE = 'label, h3, h4';
const FOCUSABLE =
  'input:not([type=hidden]), select, textarea, button, [tabindex]:not([tabindex="-1"])';
const HIGHLIGHT_MS = 1600;
const REVEAL_WAIT_FRAMES = 60;

const attr = (value: string) => value.replace(/["\\]/g, '\\$&');
const fieldRow = (field: string) => `[data-field="${attr(field)}"]`;
const fieldBlock = (field: string) => `[data-fields~="${attr(field)}"]`;

function isTypingTarget(t: HTMLElement): boolean {
  return (
    t.isContentEditable ||
    !!t.closest(
      'input, textarea, select, [role="combobox"], [role="listbox"], [role="menu"]',
    )
  );
}

export interface SectionSidebarLayoutOptions<V extends string> {
  /** Resets to the first section each time this turns true. */
  open: boolean;
  sections: SettingsSection<V>[];
  testIdPrefix: string;
  sectionRef?: React.Ref<SettingsDialogHandle<V>>;
  searchPlaceholder?: string;
  /** Requested section, e.g. from the URL; falls back to the first when unknown or null. */
  value?: string | null;
  onValueChange?: (value: V) => void;
  /** Section search box with `/` and Ctrl/Cmd+K shortcuts. */
  searchable?: boolean;
  /** Accessible name of the section navigation and its ungrouped sections. */
  navLabel?: string;
  sidebarWidth?: string;
}

/** Searchable section sidebar (a drawer on phones) and section panels for a dialog. */
export function useSectionSidebarLayout<V extends string>({
  open,
  sections,
  testIdPrefix,
  sectionRef,
  searchPlaceholder = 'Search settings',
  value,
  onValueChange,
  searchable = true,
  navLabel = 'Settings',
  sidebarWidth = '15rem',
}: SectionSidebarLayoutOptions<V>) {
  const isMobile = useMediaQuery('(max-width: 767px)');
  const first = sections[0].value;
  const [localActive, setActive] = React.useState<V>(first);
  const requested = value === undefined ? localActive : value;
  const active = sections.find((s) => s.value === requested)?.value ?? first;
  const [visited, setVisited] = React.useState<Set<V>>(() => new Set([active]));
  if (!visited.has(active)) setVisited(new Set(visited).add(active));
  const [query, setQuery] = React.useState('');
  const [hits, setHits] = React.useState<SearchHit<V>[]>([]);
  const [cursor, setCursor] = React.useState(0);
  const [domVersion, setDomVersion] = React.useState(0);
  const [wasOpen, setWasOpen] = React.useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setActive(first);
      setVisited(new Set([first]));
      setQuery('');
    }
  }

  const [navOpen, setNavOpen] = React.useState(false);
  const navToggleRef = React.useRef<HTMLButtonElement>(null);
  const focusSearchOnOpen = React.useRef(false);
  const pendingNavJump = React.useRef<(() => void) | null>(null);
  if ((!open || !isMobile) && navOpen) setNavOpen(false);

  const panelEls = React.useRef(new Map<V, HTMLElement>());
  const searchRef = React.useRef<HTMLInputElement>(null);
  const rafRef = React.useRef(0);
  const highlightRef = React.useRef<{ el: HTMLElement; timer: number } | null>(
    null,
  );
  const statusId = React.useId();
  const hitIdPrefix = React.useId();
  const groupIdPrefix = React.useId();

  const onValueChangeRef = React.useRef(onValueChange);
  onValueChangeRef.current = onValueChange;
  const showSection = React.useCallback((next: V) => {
    setActive(next);
    setVisited((prev) => (prev.has(next) ? prev : new Set(prev).add(next)));
    onValueChangeRef.current?.(next);
  }, []);
  const selectSection = React.useCallback(
    (next: V) => {
      setNavOpen(false);
      showSection(next);
    },
    [showSection],
  );
  const sectionsRef = React.useRef(sections);
  sectionsRef.current = sections;
  const sectionOfField = React.useCallback(
    (field: string, within?: readonly string[]): V | undefined => {
      const inScope = (value: string) => !within || within.includes(value);
      for (const selector of [fieldRow(field), fieldBlock(field)]) {
        for (const [value, panel] of panelEls.current) {
          if (inScope(value) && panel.querySelector(selector)) return value;
        }
      }
      return sectionsRef.current.find(
        (s) => inScope(s.value) && s.fields && field in s.fields,
      )?.value;
    },
    [],
  );
  const openRef = React.useRef(open);
  openRef.current = open;
  const mountedRef = React.useRef(false);
  React.useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const q = React.useMemo(
    () => (searchable ? terms(query) : []),
    [searchable, query],
  );
  const searching = q.length > 0;
  const sectionKey = sections.map((s) => s.value).join('|');
  const isMounted = (s: SettingsSection<V>) => {
    const policy = s.mountPolicy ?? (s.lazy ? 'visited' : 'always');
    if (policy === 'always') return true;
    if (policy === 'active') return s.value === active;
    return visited.has(s.value);
  };

  // Fields come and go with form state (conditional sections, lazy data).
  React.useEffect(() => {
    if (!searching) return;
    const observer = new MutationObserver(() => setDomVersion((v) => v + 1));
    for (const panel of panelEls.current.values()) {
      observer.observe(panel, {
        childList: true,
        subtree: true,
        characterData: true,
      });
    }
    return () => observer.disconnect();
  }, [searching, visited, sectionKey]);

  React.useLayoutEffect(() => {
    if (!searching) {
      setHits([]);
      return;
    }
    const found: SearchHit<V>[] = [];
    const seen = new Set<string>();
    // Scoped per section; a row registered under another section (signup rules
    // render on Event) falls back to the field name when only one section has it.
    const registry = new Map<string, SettingsFieldInfo>();
    const byField = new Map<string, SettingsFieldInfo[]>();
    for (const s of sections) {
      for (const [field, info] of Object.entries(s.fields ?? {})) {
        registry.set(`${s.value}:${field}`, info);
        byField.set(field, [...(byField.get(field) ?? []), info]);
      }
    }
    const infoFor = (
      section: V,
      field: string,
    ): SettingsFieldInfo | undefined => {
      const scoped = registry.get(`${section}:${field}`);
      if (scoped) return scoped;
      const all = byField.get(field);
      return all?.length === 1 ? all[0] : undefined;
    };
    // Every term must appear in the label, description or keywords.
    const add = (hit: SearchHit<V>, rest: string) => {
      if (matches(`${hit.label} ${rest}`, q)) found.push(hit);
    };

    // Rendered labels and headings, enriched by the registry when they sit in a field row.
    for (const s of sections) {
      const panel = panelEls.current.get(s.value);
      if (!panel) continue;
      panel.querySelectorAll<HTMLElement>(SEARCHABLE).forEach((el, i) => {
        const label = el.textContent?.trim();
        if (!label) return;
        // Only a row's first label names the field; option labels inside it stay plain hits.
        const row = el.closest<HTMLElement>('[data-field]');
        const field =
          row && row.querySelector('label') === el
            ? row.dataset.field
            : undefined;
        if (field) {
          const scoped = `${s.value}:${field}`;
          if (seen.has(scoped)) return;
          seen.add(scoped);
        }
        const info = field ? infoFor(s.value, field) : undefined;
        const description = field
          ? row
              ?.querySelector('[id$="-form-item-description"]')
              ?.textContent?.trim()
          : undefined;
        add(
          { key: `${s.value}:${i}`, section: s.value, label, el, field },
          [
            description ?? info?.description ?? '',
            ...(info?.keywords ?? []),
          ].join(' '),
        );
      });
    }

    // Registered fields not rendered: inside a collapsed block, or in a lazy section not visited yet.
    for (const s of sections) {
      for (const [field, info] of Object.entries(s.fields ?? {})) {
        if (seen.has(`${s.value}:${field}`)) continue;
        let section: V | undefined;
        let el: HTMLElement | undefined;
        for (const [value, panel] of panelEls.current) {
          const block = panel.querySelector<HTMLElement>(fieldBlock(field));
          if (block) {
            section = value;
            el = block;
            break;
          }
        }
        if (!section && !isMounted(s)) section = s.value;
        if (!section || seen.has(`${section}:${field}`)) continue;
        seen.add(`${section}:${field}`);
        add(
          { key: `${section}:${field}`, section, label: info.label, el, field },
          [info.description ?? '', ...(info.keywords ?? [])].join(' '),
        );
      }
    }
    setHits(found);
    setCursor(0);
    // `sections` is a fresh array each render; sectionKey tracks its identity.
  }, [q, visited, active, sectionKey, domVersion]);

  const matchedSections = new Set<V>(hits.map((h) => h.section));
  for (const s of sections) {
    if (matches([s.label, ...(s.keywords ?? [])].join(' '), q)) {
      matchedSections.add(s.value);
    }
  }
  // The active category stays listed so focus never lands on a missing tab.
  const visible = searching
    ? sections.filter((s) => matchedSections.has(s.value) || s.value === active)
    : sections;
  const noMatches = searching && matchedSections.size === 0;

  const clearHighlight = React.useCallback(() => {
    const h = highlightRef.current;
    if (!h) return;
    window.clearTimeout(h.timer);
    delete h.el.dataset.searchHit;
    highlightRef.current = null;
  }, []);

  React.useEffect(() => {
    if (open) return;
    cancelAnimationFrame(rafRef.current);
    clearHighlight();
  }, [open, clearHighlight]);
  React.useEffect(
    () => () => {
      cancelAnimationFrame(rafRef.current);
      clearHighlight();
    },
    [clearHighlight],
  );

  const highlight = React.useCallback(
    (target: HTMLElement, focusable: HTMLElement | null) => {
      target.scrollIntoView({ block: 'center', behavior: 'smooth' });
      if (focusable) {
        focusable.focus({ preventScroll: true });
      } else {
        target.tabIndex = -1;
        target.focus({ preventScroll: true });
      }
      clearHighlight();
      target.dataset.searchHit = '';
      highlightRef.current = {
        el: target,
        timer: window.setTimeout(clearHighlight, HIGHLIGHT_MS),
      };
    },
    [clearHighlight],
  );

  const revealLabel = React.useCallback(
    (label: HTMLElement) => {
      const asLabel = label instanceof HTMLLabelElement ? label : null;
      const row = label.closest<HTMLElement>('[data-field]');
      const target =
        row ?? (asLabel ? (asLabel.parentElement ?? asLabel) : label);
      const focusable =
        asLabel?.control ??
        (asLabel?.htmlFor ? document.getElementById(asLabel.htmlFor) : null) ??
        (asLabel || row ? target.querySelector<HTMLElement>(FOCUSABLE) : null);
      highlight(target, focusable);
    },
    [highlight],
  );

  const jumpTo = React.useCallback(
    (hit: SearchHit<V>, panelFallback = false) => {
      if (hit.el && !hit.el.isConnected) return;
      selectSection(hit.section);
      cancelAnimationFrame(rafRef.current);
      const reveal = (framesLeft = REVEAL_WAIT_FRAMES) => {
        rafRef.current = requestAnimationFrame(() => {
          const panel = panelEls.current.get(hit.section);
          // A controlled `value` (e.g. a URL param) can commit after the
          // drawer closes; hidden fields can't take focus, so wait for it.
          if (panel?.hidden && framesLeft > 0) {
            reveal(framesLeft - 1);
            return;
          }
          const row = hit.field
            ? panel?.querySelector<HTMLElement>(fieldRow(hit.field))
            : null;
          if (row) {
            revealLabel(row.querySelector<HTMLElement>('label') ?? row);
            return;
          }
          const block =
            hit.el?.matches('[data-fields]') === true
              ? hit.el
              : hit.field
                ? panel?.querySelector<HTMLElement>(fieldBlock(hit.field))
                : null;
          if (block && hit.field) {
            const trigger = block.querySelector<HTMLElement>(
              '[aria-expanded="false"]:not(:disabled)',
            );
            if (!trigger) {
              highlight(block, block.querySelector<HTMLElement>(FOCUSABLE));
              return;
            }
            trigger.click();
            const field = hit.field;
            rafRef.current = requestAnimationFrame(() => {
              const opened = block.querySelector<HTMLElement>(fieldRow(field));
              if (opened)
                revealLabel(
                  opened.querySelector<HTMLElement>('label') ?? opened,
                );
              else highlight(block, trigger);
            });
            return;
          }
          if (hit.el) revealLabel(hit.el);
          else if (panelFallback && panel) highlight(panel, panel);
        });
      };
      if (isMobile && navOpen) pendingNavJump.current = reveal;
      else reveal();
    },
    [selectSection, highlight, revealLabel, isMobile, navOpen],
  );

  const revealField = React.useCallback(
    (field: string, fallbackSection: V) => {
      if (!mountedRef.current || !openRef.current) return;
      const known = (value: V | undefined) =>
        value !== undefined &&
        sectionsRef.current.some((s) => s.value === value);
      const owner = sectionOfField(field);
      const section = known(owner)
        ? owner
        : known(fallbackSection)
          ? fallbackSection
          : undefined;
      if (section === undefined) return;
      setQuery('');
      jumpTo(
        { key: `${section}:${field}`, section, label: field, field },
        true,
      );
    },
    [sectionOfField, jumpTo],
  );

  React.useImperativeHandle(
    sectionRef,
    () => ({ selectSection, revealField, sectionOfField }),
    [selectSection, revealField, sectionOfField],
  );

  React.useEffect(() => {
    if (!open || !searchable) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.altKey) return;
      const t = e.target as HTMLElement | null;
      const root = (searchRef.current ?? navToggleRef.current)?.closest(
        '[role="dialog"]',
      );
      if (!t || !root?.contains(t)) return;
      const commandK =
        e.key.toLowerCase() === 'k' && (e.metaKey || e.ctrlKey) && !e.shiftKey;
      const slash =
        e.key === '/' && !e.metaKey && !e.ctrlKey && !isTypingTarget(t);
      if (!commandK && !slash) return;
      e.preventDefault();
      if (!searchRef.current) {
        focusSearchOnOpen.current = true;
        setNavOpen(true);
        return;
      }
      searchRef.current.focus();
      searchRef.current.select();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open, searchable]);

  const onSearchKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Escape' && query) {
      setQuery('');
      return;
    }
    if (hits.length > 0) {
      const last = hits.length - 1;
      const next: Record<string, number> = {
        ArrowDown: cursor >= last ? 0 : cursor + 1,
        ArrowUp: cursor <= 0 ? last : cursor - 1,
        Home: 0,
        End: last,
      };
      if (e.key in next) {
        e.preventDefault();
        setCursor(next[e.key]);
        document
          .getElementById(`${hitIdPrefix}-${next[e.key]}`)
          ?.scrollIntoView({ block: 'nearest' });
        return;
      }
    }
    if (e.key !== 'Enter') return;
    // Keep FormDialog's Enter-to-submit away from the search box.
    e.preventDefault();
    e.stopPropagation();
    const firstMatch = visible.find((s) => matchedSections.has(s.value));
    const picked = hits[cursor] ?? hits[0];
    if (picked) jumpTo(picked);
    else if (firstMatch) selectSection(firstMatch.value);
  };

  const sectionLabel = (value: V) => {
    const s = sections.find((x) => x.value === value);
    return s?.group ? `${s.label} · ${s.group}` : s?.label;
  };

  const groups: { name?: string; items: SettingsSection<V>[] }[] = [];
  for (const s of visible) {
    let g = groups.find((x) => x.name === s.group);
    if (!g) groups.push((g = { name: s.group, items: [] }));
    g.items.push(s);
  }

  const status = !searching
    ? ''
    : noMatches
      ? `No settings match “${query.trim()}”`
      : `${hits.length} matching ${hits.length === 1 ? 'setting' : 'settings'}`;

  const search = searchable && (
    <NavigationSearchField
      ref={searchRef}
      value={query}
      onValueChange={setQuery}
      onKeyDown={onSearchKeyDown}
      placeholder={searchPlaceholder}
      label={searchPlaceholder}
      status={status}
      statusId={statusId}
      aria-keyshortcuts="/ Control+K Meta+K"
      aria-controls={hits.length > 0 ? `${hitIdPrefix}-list` : undefined}
      aria-activedescendant={
        hits.length > 0 ? `${hitIdPrefix}-${cursor}` : undefined
      }
      data-escape-clears=""
      data-testid={`${testIdPrefix}-search`}
      shortcutHint={
        !query && (
          <Kbd className="pointer-events-none absolute top-1/2 right-2 -translate-y-1/2">
            /
          </Kbd>
        )
      }
    />
  );

  const emptyState = noMatches && (
    <p
      className="px-2 py-3 text-sm text-muted-foreground"
      data-testid={`${testIdPrefix}-search-empty`}
    >
      {status}
    </p>
  );

  const hitList = hits.length > 0 && (
    <ul
      id={`${hitIdPrefix}-list`}
      role="listbox"
      aria-label="Matching settings"
      className="flex flex-col gap-0.5"
    >
      {hits.map((hit, i) => (
        <li key={hit.key} role="none">
          <Button
            type="button"
            variant="ghost"
            role="option"
            id={`${hitIdPrefix}-${i}`}
            aria-selected={i === cursor}
            onClick={() => jumpTo(hit)}
            onMouseMove={() => setCursor(i)}
            data-testid={`${testIdPrefix}-search-hit`}
            data-active={i === cursor || undefined}
            size="content-sm"
            touch
            className="group w-full flex-col items-start justify-center gap-0.5 px-2 text-left font-normal data-[active]:bg-accent data-[active]:text-accent-foreground"
          >
            <span className="min-w-0 break-words">{hit.label}</span>
            <span className="text-xs text-muted-foreground group-data-[active]:text-accent-foreground/85">
              {sectionLabel(hit.section)}
            </span>
          </Button>
        </li>
      ))}
    </ul>
  );

  const nav = (inDrawer: boolean) => (
    <SidebarProvider
      keyboardShortcut={false}
      className={cn(
        'min-h-0 flex-none',
        inDrawer ? 'h-full w-full flex-1' : 'w-auto',
      )}
      style={{ '--sidebar-width': sidebarWidth } as React.CSSProperties}
    >
      <Sidebar
        collapsible="none"
        className={cn(
          'h-full',
          inDrawer
            ? 'w-full bg-transparent'
            : 'rounded-lg border border-sidebar-border',
        )}
        data-testid={`${testIdPrefix}-sidebar`}
      >
        {search && <SidebarHeader>{search}</SidebarHeader>}
        <SidebarContent>
          {searching && (
            <SidebarGroup className="pb-0">
              <SidebarGroupLabel>Categories</SidebarGroupLabel>
              {emptyState}
            </SidebarGroup>
          )}
          <TabsPrimitive.List asChild aria-label={navLabel} tabIndex={-1}>
            <div>
              {groups.map((g) => {
                const labelId = `${groupIdPrefix}-${g.name ?? ''}`;
                return (
                  <SidebarGroup
                    key={g.name ?? ''}
                    role="group"
                    aria-labelledby={g.name ? labelId : undefined}
                    aria-label={g.name ? undefined : navLabel}
                  >
                    {g.name && (
                      <SidebarGroupLabel id={labelId}>
                        {g.name}
                      </SidebarGroupLabel>
                    )}
                    <SidebarGroupContent>
                      <SidebarMenu role="none">
                        {g.items.map((s) => {
                          const Icon = s.icon;
                          return (
                            <SidebarMenuItem key={s.value} role="none">
                              <TabsPrimitive.Trigger
                                value={s.value}
                                tabIndex={active === s.value ? 0 : -1}
                                asChild
                              >
                                <SidebarMenuButton
                                  isActive={active === s.value}
                                  size={inDrawer ? 'lg' : 'default'}
                                  data-testid={`${testIdPrefix}-tab-${s.value}`}
                                  data-invalid={s.invalid || undefined}
                                  onClick={() => setNavOpen(false)}
                                  className={cn(
                                    'cursor-pointer',
                                    searching &&
                                      !matchedSections.has(s.value) &&
                                      'opacity-60',
                                  )}
                                >
                                  {Icon && <Icon />}
                                  <span className="min-w-0 flex-1 truncate">
                                    {s.label}
                                  </span>
                                  {s.status ? (
                                    <SectionStatusMark
                                      status={s.status}
                                      invalid={s.invalid}
                                      testId={`${testIdPrefix}-tab-${s.value}-status`}
                                    />
                                  ) : (
                                    s.invalid && <InvalidDot />
                                  )}
                                </SidebarMenuButton>
                              </TabsPrimitive.Trigger>
                            </SidebarMenuItem>
                          );
                        })}
                      </SidebarMenu>
                    </SidebarGroupContent>
                  </SidebarGroup>
                );
              })}
            </div>
          </TabsPrimitive.List>
          {hitList && (
            <SidebarGroup>
              <SidebarGroupLabel>Matching settings</SidebarGroupLabel>
              <SidebarGroupContent>{hitList}</SidebarGroupContent>
            </SidebarGroup>
          )}
        </SidebarContent>
      </Sidebar>
    </SidebarProvider>
  );

  const activeSection = sections.find((s) => s.value === active);
  const ActiveIcon = activeSection?.icon;
  const anyInvalid = sections.some((s) => s.invalid);
  const mobileNav = (
    <Sheet open={navOpen} onOpenChange={setNavOpen}>
      <SheetTrigger asChild>
        <Button
          ref={navToggleRef}
          type="button"
          variant="outline"
          size="content"
          touch
          aria-label={`${navLabel}, showing ${activeSection?.label ?? ''}`}
          data-testid={`${testIdPrefix}-nav-toggle`}
          className="w-full justify-start gap-3 bg-base-800 px-3 font-normal"
        >
          <span className="relative grid size-7 place-items-center rounded-md bg-base-600">
            <Menu className="size-4" />
            {anyInvalid && (
              <span className="absolute -top-0.5 -right-0.5">
                <InvalidDot />
              </span>
            )}
          </span>
          {ActiveIcon && (
            <ActiveIcon className="size-4 text-muted-foreground" />
          )}
          <span className="font-semibold">{activeSection?.label}</span>
          {activeSection?.group && (
            <span className="min-w-0 truncate text-xs text-muted-foreground">
              · {activeSection.group}
            </span>
          )}
        </Button>
      </SheetTrigger>
      <SheetContent
        side="left"
        // Close without the exit slide: while it animates the drawer still
        // owns focus and Escape, so keys meant for the dialog are swallowed.
        className="flex w-[85vw] max-w-xs flex-col gap-0 p-0 pt-12 data-[state=closed]:animate-none!"
        onOpenAutoFocus={(e) => {
          if (!focusSearchOnOpen.current) return;
          focusSearchOnOpen.current = false;
          e.preventDefault();
          searchRef.current?.focus();
        }}
        onCloseAutoFocus={(e) => {
          const reveal = pendingNavJump.current;
          pendingNavJump.current = null;
          if (!reveal) return;
          e.preventDefault();
          if (openRef.current && mountedRef.current) reveal();
        }}
      >
        <SheetTitle className="absolute top-4 left-4 text-base">
          Sections
        </SheetTitle>
        <SheetDescription className="sr-only">
          Choose a section{searchable ? ' or search for a setting' : ''}
        </SheetDescription>
        {nav(true)}
      </SheetContent>
    </Sheet>
  );

  // `body` keeps its tree position across layouts so crossing the breakpoint
  // swaps only the navigation, never remounting the form.
  const frame = (body: React.ReactNode) => (
    <Tabs
      value={active}
      onValueChange={(v) => showSection(v as V)}
      orientation="vertical"
      className={cn(
        'min-h-0 flex-1',
        isMobile ? 'flex-col gap-3' : 'flex-row gap-6',
      )}
    >
      {isMobile ? mobileNav : nav(false)}
      {body}
    </Tabs>
  );

  const panels = sections.map((s) => (
    <TabsContent
      key={s.value}
      value={s.value}
      ref={(el: HTMLDivElement | null) => {
        if (el) panelEls.current.set(s.value, el);
        else panelEls.current.delete(s.value);
      }}
      forceMount={isMounted(s) ? true : undefined}
      // Radix leaves force-mounted panels visible; hide inactive ones.
      hidden={active !== s.value}
      // Phone tab triggers unmount with the drawer, so name panels directly.
      {...(isMobile && {
        'aria-label': s.label,
        'aria-labelledby': undefined,
      })}
      data-section={s.value}
      className={cn(
        'flex w-full max-w-5xl flex-col gap-4',
        'data-[search-hit]:rounded-md data-[search-hit]:ring-2 data-[search-hit]:ring-ring data-[search-hit]:ring-offset-2 data-[search-hit]:ring-offset-background',
        '[&_[data-search-hit]]:rounded-md [&_[data-search-hit]]:ring-2 [&_[data-search-hit]]:ring-ring [&_[data-search-hit]]:ring-offset-2 [&_[data-search-hit]]:ring-offset-background',
      )}
    >
      {s.content}
    </TabsContent>
  ));

  return { frame, panels, isMobile };
}
