import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { FormDialog } from '~/components/ui/dialogs';
import { Form } from '~/components/ui/form';
import {
  templateNameTakenMessage,
  toastSeasonError,
  useTemplateMutations,
} from '../mutations';
import {
  TemplateFormSchema,
  safeTimezone,
  seasonConfigDefaults,
  seasonConfigFromTemplate,
  toTemplateWrite,
  type SeasonTemplateOut,
  type TemplateFormValues,
} from '../schemas';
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
  const { create, update } = useTemplateMutations(leagueId);
  const isSubmitting = create.isPending || update.isPending;

  async function onSubmit(values: TemplateFormValues) {
    if (isSubmitting) return;
    try {
      const body = toTemplateWrite(values, template);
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
      </Form>
    </FormDialog>
  );
}
