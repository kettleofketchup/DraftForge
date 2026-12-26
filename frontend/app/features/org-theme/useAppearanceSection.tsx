import { zodResolver } from '@hookform/resolvers/zod';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  useEffect,
  useMemo,
  useState,
  type ReactNode,
  type RefObject,
} from 'react';
import { useForm, type FieldPath } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';

import type { SettingsDialogHandle } from '~/components/patterns/SettingsDialog';
import {
  submitForm,
  type SettingsFormUnit,
} from '~/components/patterns/settingsSaveBar';
import { Skeleton } from '~/components/ui/skeleton';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import { setThemePreview } from '~/theme/inputs';

import {
  orgThemeKey,
  orgThemeQueryOptions,
  resetOrgTheme,
  saveOrgTheme,
} from './api';
import { AppearanceFields } from './AppearanceFields';
import {
  AppearanceSchema,
  SITE_DEFAULT_VALUES,
  toFormValues,
  toUpdate,
  type AppearanceValues,
} from './form';

const log = getLogger('OrgAppearance');

const SECTION_ID = 'appearance';

const FieldErrorsSchema = z.object({
  response: z.object({
    data: z.object({ errors: z.record(z.string(), z.string()) }),
  }),
});

const isField = (name: string): name is FieldPath<AppearanceValues> =>
  name in SITE_DEFAULT_VALUES;

export function useAppearanceSection(
  organizationId: number,
  enabled: boolean,
  sectionsRef: RefObject<SettingsDialogHandle<string> | null>,
): { content: ReactNode; unit: SettingsFormUnit } {
  const queryClient = useQueryClient();
  const { data, isLoading, isError, error } = useQuery({
    ...orgThemeQueryOptions(organizationId),
    enabled,
  });
  const form = useForm<AppearanceValues>({
    resolver: zodResolver(AppearanceSchema),
    mode: 'onChange',
    defaultValues: toFormValues(data ?? null),
  });

  // Fields mount only after the form holds the saved theme: Radix Select's
  // hidden native select emits onChange('') when its value changes after mount.
  const [hydrated, setHydrated] = useState(false);
  useEffect(() => {
    if (data === undefined) return;
    if (!form.formState.isDirty) form.reset(toFormValues(data));
    setHydrated(true);
  }, [data, form]);

  useEffect(() => {
    if (!enabled) return;
    return () => setThemePreview(undefined);
  }, [enabled, organizationId]);

  const showErrors = (err: unknown): void => {
    const parsed = FieldErrorsSchema.safeParse(err);
    const errors = parsed.success ? parsed.data.response.data.errors : {};
    for (const [name, message] of Object.entries(errors))
      if (isField(name)) form.setError(name, { type: 'server', message });
    const message = extractApiError(err) ?? 'Could not save the theme';
    form.setError('root.server', {
      message: [message, errors.non_field_errors].filter(Boolean).join(' '),
    });
    toast.error(message);
  };

  const onSubmit =
    (select: boolean) =>
    async (values: AppearanceValues): Promise<boolean> => {
      const update = toUpdate(values);
      try {
        const saved = update
          ? await saveOrgTheme(organizationId, update)
          : await resetOrgTheme(organizationId);
        // A refetch that began before the save must not bring the old theme back.
        const queryKey = orgThemeKey(organizationId);
        await queryClient.cancelQueries({ queryKey });
        queryClient.setQueryData(queryKey, saved);
        form.reset(toFormValues(saved));
        setThemePreview(undefined);
        return true;
      } catch (err) {
        log.error('org_theme_save_failed', { org_id: organizationId, err });
        showErrors(err);
        if (select) sectionsRef.current?.selectSection(SECTION_ID);
        return false;
      }
    };

  const onInvalid = (select: boolean) => (): void => {
    if (select) sectionsRef.current?.selectSection(SECTION_ID);
    toast.error('Please fix the highlighted fields');
  };

  const unit: SettingsFormUnit = {
    id: SECTION_ID,
    isDirty: enabled && form.formState.isDirty,
    save: (opts) => {
      const select = opts?.select !== false;
      return submitForm(form, onSubmit(select), onInvalid(select));
    },
    discard: () => {
      if (data !== undefined) form.reset(toFormValues(data));
      setThemePreview(undefined);
    },
  };

  // Memoized: dirty and error changes re-render the dialog, not these fields.
  const content = useMemo(
    () => (
      <section
        data-testid="org-settings-appearance"
        className="rounded-lg border border-border p-6"
      >
        <h2 className="text-lg font-semibold">Appearance</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          How your organization&apos;s pages look to everyone, including
          leagues, events, tournaments and drafts.
        </p>
        {isLoading && (
          <div className="mt-4 flex flex-col gap-3">
            <Skeleton className="h-9 w-full" />
            <Skeleton className="h-32 w-full" />
          </div>
        )}
        {isError && !hydrated && (
          <p
            className="mt-4 text-sm text-destructive"
            data-testid="appearance-load-error"
          >
            {extractApiError(error) ?? 'Failed to load the theme'}
          </p>
        )}
        {hydrated && <AppearanceFields form={form} />}
      </section>
    ),
    [isLoading, isError, error, hydrated, form],
  );

  return { content, unit };
}
