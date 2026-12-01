import { Lock } from 'lucide-react';
import * as React from 'react';
import { Badge } from '~/components/ui/badge';
import { TabsList, TabsTrigger } from '~/components/ui/tabs';
import { cn } from '~/lib/utils';

export interface FormTabItem {
  value: string;
  label: string;
  icon?: React.ComponentType<{ className?: string }>;
  /** Marks a tab holding a field with a validation error. */
  invalid?: boolean;
  status?: SectionStatus;
}

export type SectionStatusTone = 'on' | 'off' | 'locked' | 'warning' | 'error';

export interface SectionStatus {
  tone: SectionStatusTone;
  label: string;
}

interface FormTabsListProps {
  tabs: FormTabItem[];
  /** Triggers get `${testIdPrefix}-tab-${value}`. */
  testIdPrefix: string;
  className?: string;
  /**
   * The Tabs value. When given, the strip's single focus stop is its active
   * tab, or its first tab when another strip holds the active one.
   */
  activeValue?: string;
}

/**
 * Tab strip for tabbed form dialogs: compact wrapping rows below sm, one full
 * width row above. Where that row overflows, the edge with hidden tabs fades
 * and the active tab scrolls into view.
 */
export function FormTabsList({
  tabs,
  testIdPrefix,
  className,
  activeValue,
}: FormTabsListProps) {
  const listRef = React.useRef<HTMLDivElement>(null);
  const [fade, setFade] = React.useState({ start: false, end: false });

  const measure = React.useCallback(() => {
    const el = listRef.current;
    if (!el) return;
    const max = el.scrollWidth - el.clientWidth;
    const start = el.scrollLeft > 1;
    const end = el.scrollLeft < max - 1;
    setFade((f) => (f.start === start && f.end === end ? f : { start, end }));
  }, []);

  React.useEffect(() => {
    const el = listRef.current;
    if (!el) return;
    let activeEl: HTMLElement | null = null;
    const reveal = () => {
      const next = el.querySelector<HTMLElement>('[data-state="active"]');
      if (!next || next === activeEl) return;
      activeEl = next;
      if (el.scrollWidth <= el.clientWidth) return;
      const left = next.offsetLeft - (el.clientWidth - next.offsetWidth) / 2;
      el.scrollTo?.({ left: Math.max(0, left) });
      measure();
    };
    reveal();
    measure();
    const mutations = new MutationObserver(reveal);
    mutations.observe(el, {
      subtree: true,
      childList: true,
      attributeFilter: ['data-state'],
    });
    const resize =
      typeof ResizeObserver === 'undefined'
        ? null
        : new ResizeObserver(measure);
    resize?.observe(el);
    return () => {
      mutations.disconnect();
      resize?.disconnect();
    };
  }, [measure]);

  return (
    <TabsList
      ref={listRef}
      onScroll={measure}
      tabIndex={activeValue === undefined ? undefined : -1}
      data-fade-start={fade.start || undefined}
      data-fade-end={fade.end || undefined}
      className={cn(
        'scroll-fade-x w-full min-h-0 flex-wrap justify-start sm:flex-nowrap overflow-x-auto [scrollbar-width:none] sm:min-h-11 sm:justify-center',
        className,
      )}
    >
      {tabs.map(({ value, label, icon: Icon, invalid, status }, index) => (
        <TabsTrigger
          key={value}
          value={value}
          tabIndex={
            activeValue === undefined
              ? undefined
              : value === activeValue ||
                  (index === 0 && !tabs.some((t) => t.value === activeValue))
                ? 0
                : -1
          }
          className="min-h-8 flex-none px-3 py-1.5 sm:min-h-10 sm:flex-1 sm:px-4 sm:py-2.5"
          data-testid={`${testIdPrefix}-tab-${value}`}
          data-invalid={invalid || undefined}
        >
          {Icon && <Icon className="h-4 w-4" />}
          {label}
          {status ? (
            <SectionStatusMark
              status={status}
              invalid={invalid}
              compact
              testId={`${testIdPrefix}-tab-${value}-status`}
            />
          ) : (
            invalid && <InvalidDot />
          )}
        </TabsTrigger>
      ))}
    </TabsList>
  );
}

export function InvalidDot({ className }: { className?: string }) {
  return (
    <span
      aria-label="Has errors"
      role="img"
      className={cn('size-2 shrink-0 rounded-full bg-destructive', className)}
    />
  );
}

const STATUS_BADGE: Record<SectionStatusTone, string> = {
  on: 'border-success/40 bg-success/10 text-success',
  off: 'border-border bg-transparent text-muted-foreground',
  locked: 'border-border bg-transparent text-muted-foreground',
  warning: 'border-warning/40 bg-warning/10 text-warning',
  error: 'border-destructive/40 bg-destructive/10 text-destructive',
};

const STATUS_DOT: Record<SectionStatusTone, string> = {
  on: 'bg-success',
  off: 'bg-muted-foreground',
  locked: 'bg-muted-foreground',
  warning: 'bg-warning',
  error: 'bg-destructive',
};

/**
 * A section's state: a text badge, or in `compact` a dot with a screen-reader
 * label. When `invalid`, the error dot takes the status dot's place.
 */
export function SectionStatusMark({
  status,
  invalid,
  compact,
  testId,
}: {
  status: SectionStatus;
  invalid?: boolean;
  compact?: boolean;
  testId: string;
}): React.ReactElement {
  if (compact) {
    return (
      <span
        data-testid={testId}
        data-status={status.tone}
        className="inline-flex shrink-0 items-center"
      >
        {invalid ? (
          <InvalidDot />
        ) : (
          <span
            data-status-dot
            aria-hidden="true"
            className={cn('size-2 rounded-full', STATUS_DOT[status.tone])}
          />
        )}
        <span className="sr-only">{status.label}</span>
      </span>
    );
  }
  return (
    <>
      <Badge
        variant="outline"
        data-testid={testId}
        data-status={status.tone}
        className={STATUS_BADGE[status.tone]}
      >
        {status.tone === 'locked' && <Lock aria-hidden="true" />}
        {status.label}
      </Badge>
      {invalid && <InvalidDot />}
    </>
  );
}
