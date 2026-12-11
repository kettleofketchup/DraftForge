import { useId } from 'react';
import {
  BrandSelect,
  BrandSelectContent,
  BrandSelectItem,
  BrandSelectTrigger,
  SelectValue,
} from '~/components/ui/brand-select';
import { Input } from '~/components/ui/input';
import { Label } from '~/components/ui/label';
import { Switch } from '~/components/ui/switch';
export function SurveySelect({
  label,
  value,
  options,
  onChange,
  disabled,
  testId,
}: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (v: string) => void;
  disabled?: boolean;
  testId?: string;
}) {
  const id = useId();
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <Label htmlFor={id}>{label}</Label>
      <BrandSelect value={value} onValueChange={onChange} disabled={disabled}>
        <BrandSelectTrigger
          id={id}
          className="w-full min-h-11"
          data-testid={testId}
        >
          <SelectValue />
        </BrandSelectTrigger>
        <BrandSelectContent>
          {options.map((o) => (
            <BrandSelectItem key={o.value} value={o.value}>
              {o.label}
            </BrandSelectItem>
          ))}
        </BrandSelectContent>
      </BrandSelect>
    </div>
  );
}
export function SurveyToggle({
  label,
  checked,
  onChange,
  disabled,
  testId,
}: {
  label: string;
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
  testId?: string;
}) {
  const id = useId();
  return (
    <div className="flex min-h-11 items-center gap-3">
      <Switch
        id={id}
        checked={checked}
        onCheckedChange={onChange}
        disabled={disabled}
        data-testid={testId}
      />
      <Label htmlFor={id}>{label}</Label>
    </div>
  );
}
export function SurveyNumber({
  label,
  value,
  onChange,
  testId,
  min = 0,
  max,
}: {
  label: string;
  value: number | null;
  onChange: (v: number | null) => void;
  testId: string;
  min?: number;
  max?: number;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        data-testid={testId}
        type="number"
        min={min}
        max={max}
        value={value ?? ''}
        onChange={(e) =>
          onChange(e.target.value === '' ? null : Number(e.target.value))
        }
      />
    </div>
  );
}
