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
const UNIT_SECONDS = { hours: 3600, days: 86400 } as const;
export function SurveyDuration({
  label,
  value,
  onChange,
  testId,
  unit,
  min = 0,
  max,
  allowBlank = false,
}: {
  label: string;
  value: number | null;
  onChange: (seconds: number | null) => void;
  testId: string;
  unit: keyof typeof UNIT_SECONDS;
  min?: number;
  max?: number;
  allowBlank?: boolean;
}) {
  const factor = UNIT_SECONDS[unit];
  return (
    <SurveyNumber
      label={label}
      testId={testId}
      min={min / factor}
      max={max === undefined ? undefined : max / factor}
      value={value === null ? null : value / factor}
      onChange={(v) =>
        onChange(v === null ? (allowBlank ? null : 0) : Math.round(v * factor))
      }
      suffix={unit}
    />
  );
}
export function SurveyNumber({
  label,
  value,
  onChange,
  testId,
  min = 0,
  max,
  suffix,
}: {
  label: string;
  value: number | null;
  onChange: (v: number | null) => void;
  testId: string;
  min?: number;
  max?: number;
  suffix?: string;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={id}>{label}</Label>
      <div className="flex items-center gap-2">
        <Input
          id={id}
          data-testid={testId}
          type="number"
          min={min}
          max={max}
          step="any"
          value={value ?? ''}
          onChange={(e) =>
            onChange(e.target.value === '' ? null : Number(e.target.value))
          }
        />
        {suffix && (
          <span className="shrink-0 text-sm text-muted-foreground">
            {suffix}
          </span>
        )}
      </div>
    </div>
  );
}
