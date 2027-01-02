import { useId } from 'react';
import { Label } from '~/components/ui/label';
import { RadioGroup, RadioGroupItem } from '~/components/ui/radio-group';
import { Textarea } from '~/components/ui/textarea';
import {
  recipientsOf,
  textProblem,
  visibleOptions,
  type Recipients,
} from '../notificationRules';
import type { MessageConfig, NotificationCatalogItem } from '../schemas';

const TEXT_MAX = 500;

const RECIPIENT_CHOICES: { value: Recipients; label: string }[] = [
  { value: 'roster', label: 'Whole roster' },
  { value: 'captains', label: 'Captains only' },
];

interface Props {
  message: MessageConfig;
  spec: NotificationCatalogItem;
  onChange: (message: MessageConfig) => void;
  readOnly?: boolean;
}

/** One message's own settings, limited to the options it supports. */
export function MessageOptions({
  message,
  spec,
  onChange,
  readOnly = false,
}: Props) {
  const id = useId();
  const options = visibleOptions(message, spec);
  const problem = textProblem(message.custom_text, spec.placeholders);
  return (
    <div className="flex flex-col gap-3">
      {options.includes('recipients') && (
        <div className="flex flex-col gap-2">
          <Label id={`${id}-recipients`}>Send to</Label>
          <RadioGroup
            aria-labelledby={`${id}-recipients`}
            className="flex flex-wrap gap-x-6 gap-y-2"
            value={recipientsOf(message)}
            onValueChange={(value) =>
              onChange({ ...message, recipients: value as Recipients })
            }
            disabled={readOnly}
          >
            {RECIPIENT_CHOICES.map(({ value, label }) => (
              <div key={value} className="flex items-center gap-2">
                <RadioGroupItem
                  value={value}
                  id={`${id}-recipients-${value}`}
                  data-testid={`notification-${spec.key}-recipients-${value}`}
                />
                <Label htmlFor={`${id}-recipients-${value}`}>{label}</Label>
              </div>
            ))}
          </RadioGroup>
        </div>
      )}
      {options.includes('text') && (
        <div className="flex flex-col gap-2">
          <Label htmlFor={`${id}-text`}>Your text</Label>
          <Textarea
            id={`${id}-text`}
            rows={2}
            maxLength={TEXT_MAX}
            placeholder="Leave blank for the standard text"
            value={message.custom_text}
            onChange={(e) =>
              onChange({ ...message, custom_text: e.target.value })
            }
            disabled={readOnly}
            aria-invalid={problem !== null}
            aria-describedby={
              problem ? `${id}-problem ${id}-hint` : `${id}-hint`
            }
            data-testid={`notification-${spec.key}-text`}
          />
          {problem && (
            <p id={`${id}-problem`} className="text-sm text-error" role="alert">
              {problem}
            </p>
          )}
          <div
            id={`${id}-hint`}
            className="flex flex-col gap-1 text-sm text-muted-foreground"
          >
            <p className="wrap-anywhere">
              Use: {spec.placeholders.map((name) => `{${name}}`).join(' ')}
            </p>
            {spec.placeholders.includes('round') && (
              <p>{'{round} reads like "Week 3" or "Semifinals".'}</p>
            )}
            <p>The details and a link are always added below your text.</p>
          </div>
        </div>
      )}
    </div>
  );
}
