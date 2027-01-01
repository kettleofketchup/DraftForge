import { ArrowDownUp } from 'lucide-react';

import type { RosterEntry } from '~/components/events/rosters.generated';
import type { EventSignupType } from '~/components/events/schemas';
import { brandBg, SecondaryButton } from '~/components/ui/buttons';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '~/components/ui/dropdown-menu';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '~/components/ui/tooltip';
import { cn } from '~/lib/utils';

import {
  defaultPlace,
  type PlaceHandler,
  type PlaceOption,
} from './placeOptions';

const LABEL = 'Sort / Place';

/** The row's one inline staff action: every click goes through onPlace. */
export function PlaceButton({
  signup,
  entry,
  options,
  disabledHint,
  onPlace,
}: {
  signup: EventSignupType;
  entry: RosterEntry;
  options: PlaceOption[];
  disabledHint: string;
  onPlace: PlaceHandler;
}) {
  const testId = `board-place-${entry.signup}`;
  const icon = <ArrowDownUp className="size-3.5" aria-hidden />;

  if (options.length === 0) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <span tabIndex={0} className="inline-flex">
            <SecondaryButton
              size="sm"
              disabled
              aria-label={LABEL}
              data-testid={testId}
            >
              {icon}
            </SecondaryButton>
          </span>
        </TooltipTrigger>
        <TooltipContent className="max-w-64">{disabledHint}</TooltipContent>
      </Tooltip>
    );
  }

  const button = (
    <SecondaryButton
      size="sm"
      aria-label={LABEL}
      data-testid={testId}
      onClick={() => onPlace(signup, entry, options)}
    >
      {icon}
    </SecondaryButton>
  );

  if (onPlace !== defaultPlace || options.length === 1) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>{button}</TooltipTrigger>
        <TooltipContent>
          {options.length === 1 ? options[0].label : LABEL}
        </TooltipContent>
      </Tooltip>
    );
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{button}</DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        className={cn(brandBg, 'border-primary/30 min-w-48 p-1.5')}
      >
        {options.map((option) => (
          <DropdownMenuItem
            key={option.id}
            data-testid={`board-place-option-${option.id}`}
            onSelect={option.run}
            className="min-h-9 cursor-pointer rounded-md px-3 py-2 text-sm hover:bg-selection/20 focus:bg-selection/20"
          >
            {option.label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
