import type { Control } from 'react-hook-form';
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import { Switch } from '~/components/ui/switch';
import { Textarea } from '~/components/ui/textarea';
import type { TemplateInfoValues } from '../schemas';

interface Props<T extends TemplateInfoValues> {
  control: Control<T>;
  testIdPrefix: 'template-form' | 'save-template';
}

/** Name, description and the default switch, shared by both template dialogs. */
export function TemplateInfoFields<T extends TemplateInfoValues>({
  control: formControl,
  testIdPrefix,
}: Props<T>) {
  const control = formControl as unknown as Control<TemplateInfoValues>;
  return (
    <>
      <FormField
        control={control}
        name="name"
        render={({ field }) => (
          <FormItem className="sm:col-span-2">
            <FormLabel>Name</FormLabel>
            <FormControl>
              <Input data-testid={`${testIdPrefix}-name`} {...field} />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={control}
        name="description"
        render={({ field }) => (
          <FormItem className="sm:col-span-2">
            <FormLabel>Description</FormLabel>
            <FormControl>
              <Textarea rows={2} {...field} />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={control}
        name="is_default"
        render={({ field }) => (
          <FormItem className="flex items-center justify-between gap-4 sm:col-span-2">
            <FormLabel>Use by default for new seasons</FormLabel>
            <FormControl>
              <Switch
                type="button"
                checked={field.value}
                onCheckedChange={field.onChange}
                data-testid={`${testIdPrefix}-default`}
              />
            </FormControl>
          </FormItem>
        )}
      />
    </>
  );
}
