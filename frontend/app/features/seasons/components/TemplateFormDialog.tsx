import { zodResolver } from '@hookform/resolvers/zod';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { FormDialog } from '~/components/ui/dialogs';
import { Form } from '~/components/ui/form';
import { Spinner } from '~/components/ui/spinner';
import {
  templateNameTakenMessage,
  toastSeasonError,
  useTemplateMutations,
} from '../mutations';
import { configHasProblems } from '../notificationRules';
import { useSeasonNotificationOptions } from '../queries';
import {
  TemplateFormSchema,
  safeTimezone,
  seasonConfigDefaults,
  seasonConfigFromTemplate,
  toTemplateWrite,
  type NotificationConfig,
  type SeasonTemplateOut,
  type TemplateFormValues,
} from '../schemas';
import { NotificationsEditor } from './NotificationsEditor';
import { Group, SeasonConfigGroups } from './SeasonConfigGroups';
import { TemplateInfoFields } from './TemplateInfoFields';

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  leagueId: number;
  leagueTimezone: string;
  /** Omit to create a new template. */
  template?: SeasonTemplateOut;
}

/** Mount it only while open so each opening starts from the stored values. */
export function TemplateFormDialog({
  open,
  onOpenChange,
  leagueId,
  leagueTimezone,
  template,
}: Props) {
  const form = useForm<TemplateFormValues>({
    resolver: zodResolver(TemplateFormSchema),
    defaultValues: template
      ? {
          name: template.name,
          description: template.description,
          is_default: template.is_default,
          ...seasonConfigFromTemplate(template),
        }
      : {
          name: '',
          description: '',
          is_default: false,
          ...seasonConfigDefaults(leagueTimezone),
        },
  });
  const options = useSeasonNotificationOptions(leagueId);
  const [draft, setDraft] = useState<NotificationConfig | null>(null);
  const notifications =
    draft ?? template?.notifications ?? options.data?.defaults;
  const { create, update } = useTemplateMutations(leagueId);
  const isSubmitting = create.isPending || update.isPending;

  async function onSubmit(values: TemplateFormValues) {
    if (isSubmitting) return;
    try {
      const body = toTemplateWrite(values, template, draft);
      if (template) await update.mutateAsync({ templateId: template.pk, body });
      else await create.mutateAsync(body);
      toast.success(template ? 'Template saved' : 'Template created');
      onOpenChange(false);
    } catch (err) {
      const taken = templateNameTakenMessage(err);
      if (taken)
        form.setError('name', { message: taken }, { shouldFocus: true });
      else toastSeasonError(err, 'Could not save the template');
    }
  }

  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title={template ? 'Edit template' : 'New template'}
      submitLabel={template ? 'Save' : 'Create'}
      isSubmitting={isSubmitting}
      submitDisabled={
        !!draft && configHasProblems(draft, options.data?.catalog ?? [])
      }
      onSubmit={form.handleSubmit(onSubmit)}
      size="lg"
      data-testid="template-form-dialog"
      submitTestId="template-form-submit"
    >
      <Form {...form}>
        <Group title="Basics">
          <TemplateInfoFields
            control={form.control}
            testIdPrefix="template-form"
          />
        </Group>
        <SeasonConfigGroups
          control={form.control}
          format={form.watch('format')}
          timezone={safeTimezone(form.watch('timezone'))}
          showTimezone
          testIdPrefix="template-form"
        />
        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 text-sm font-semibold text-muted-foreground">
            Discord messages
          </legend>
          {options.data && notifications ? (
            <NotificationsEditor
              value={notifications}
              onChange={setDraft}
              catalog={options.data.catalog}
              scope={{ leagueId, kind: 'template' }}
              discordLinked={options.data.discord_linked}
            />
          ) : options.isError ? (
            <p className="text-sm text-error" role="alert">
              Could not load the Discord messages.{' '}
              {template
                ? 'Saving keeps the ones this template has.'
                : 'The template gets the usual ones.'}
            </p>
          ) : (
            <div
              className="flex justify-center py-4"
              data-testid="template-form-notifications-loading"
            >
              <Spinner className="size-5 text-muted-foreground" />
            </div>
          )}
        </fieldset>
      </Form>
    </FormDialog>
  );
}
