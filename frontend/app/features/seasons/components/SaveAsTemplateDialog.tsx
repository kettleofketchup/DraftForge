import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { FormDialog } from '~/components/ui/dialogs';
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
} from '~/components/ui/form';
import { Switch } from '~/components/ui/switch';
import {
  templateNameTakenMessage,
  toastSeasonError,
  useSaveAsTemplate,
} from '../mutations';
import {
  SaveAsTemplateFormSchema,
  type SaveAsTemplateFormValues,
  type SeasonDetail,
} from '../schemas';
import { TemplateInfoFields } from './TemplateInfoFields';

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  season: SeasonDetail;
}

/** Mount it only while open so each opening starts empty. */
export function SaveAsTemplateDialog({ open, onOpenChange, season }: Props) {
  const form = useForm<SaveAsTemplateFormValues>({
    resolver: zodResolver(SaveAsTemplateFormSchema),
    defaultValues: {
      name: '',
      description: '',
      is_default: false,
      notifications_enabled: true,
    },
  });
  const save = useSaveAsTemplate(season);

  async function onSubmit(values: SaveAsTemplateFormValues) {
    if (save.isPending) return;
    try {
      await save.mutateAsync(values);
      toast.success('Template saved');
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
      title="Save as template"
      description="Keeps this season's rules for new seasons. Dates, teams and divisions are not included."
      submitLabel="Save"
      isSubmitting={save.isPending}
      onSubmit={form.handleSubmit(onSubmit)}
      size="sm"
      data-testid="save-template-dialog"
      submitTestId="save-template-submit"
    >
      <Form {...form}>
        <TemplateInfoFields
          control={form.control}
          testIdPrefix="save-template"
        />
        <FormField
          control={form.control}
          name="notifications_enabled"
          render={({ field }) => (
            <FormItem className="flex items-center justify-between gap-4 sm:col-span-2">
              <FormLabel>
                Send Discord messages in seasons created from this template
              </FormLabel>
              <FormControl>
                <Switch
                  type="button"
                  checked={field.value}
                  onCheckedChange={field.onChange}
                  data-testid="save-template-notifications"
                />
              </FormControl>
            </FormItem>
          )}
        />
      </Form>
    </FormDialog>
  );
}
