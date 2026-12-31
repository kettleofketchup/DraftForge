import { Check } from 'lucide-react';

import { PrimaryButton } from '~/components/ui/buttons';
import { cn } from '~/lib/utils';
import type { ThemeDef, ThemeId } from '~/theme/registry';
import { ThemeSpecimen } from './ThemeSpecimen';

export interface ThemeTileProps {
  theme: ThemeDef & { id: ThemeId };
  inUse: boolean;
  onUse: (id: ThemeId) => void;
}

/** Drawn in the theme it stands for. */
export function ThemeTile({ theme, inUse, onUse }: ThemeTileProps) {
  const { id, name, description } = theme;
  return (
    <li
      data-theme={id}
      data-testid={`theme-tile-${id}`}
      className={cn(
        'dark flex flex-col gap-4 rounded-card border bg-background p-4 text-foreground',
        inUse && 'ring-2 ring-ring',
      )}
    >
      <div className="flex flex-1 flex-col gap-1">
        <h2 className="text-xl font-semibold">{name}</h2>
        <p className="text-sm text-muted-foreground">{description}</p>
      </div>
      <ThemeSpecimen theme={id} compact />
      <PrimaryButton
        className="w-full"
        aria-pressed={inUse}
        onClick={() => onUse(id)}
        data-testid={`theme-use-${id}`}
      >
        {inUse ? (
          <>
            <Check aria-hidden />
            In use
            <span className="sr-only">: {name}</span>
          </>
        ) : (
          `Use ${name}`
        )}
      </PrimaryButton>
    </li>
  );
}
