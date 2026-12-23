import type { ComponentProps, ReactNode } from 'react';
import { Spinner } from '~/components/ui/spinner';
import { cn } from '~/lib/utils';

export function SurveyPage({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      className={cn(
        'mx-auto flex w-full max-w-2xl flex-col gap-6 p-4 sm:p-6',
        className,
      )}
      {...props}
    />
  );
}

const tones = {
  neutral: { box: 'border-border', icon: 'text-primary' },
  success: { box: 'border-success/40', icon: 'text-success' },
  warning: { box: 'border-warning/40', icon: 'text-warning' },
  error: { box: 'border-destructive/50', icon: 'text-destructive' },
} as const;

export function SurveyNotice({
  icon,
  title,
  children,
  actions,
  tone = 'neutral',
  className,
  ...props
}: Omit<ComponentProps<'section'>, 'title'> & {
  icon: ReactNode;
  title: ReactNode;
  actions?: ReactNode;
  tone?: keyof typeof tones;
}) {
  return (
    <section
      className={cn(
        'flex flex-col items-center gap-3 rounded-xl border bg-base-500 p-6 text-center sm:p-8',
        tones[tone].box,
        className,
      )}
      {...props}
    >
      <span
        className={cn('[&>svg]:size-10', tones[tone].icon)}
        aria-hidden="true"
      >
        {icon}
      </span>
      <h2 className="text-lg font-semibold">{title}</h2>
      {children && <div className="text-muted-foreground">{children}</div>}
      {actions && (
        <div className="mt-2 flex flex-wrap justify-center gap-3">
          {actions}
        </div>
      )}
    </section>
  );
}

export function SurveyLoading({ label }: { label: string }) {
  return (
    <SurveyPage>
      <p
        role="status"
        className="flex items-center justify-center gap-2 py-12 text-muted-foreground"
      >
        <Spinner aria-hidden="true" role="presentation" />
        {label}
      </p>
    </SurveyPage>
  );
}
