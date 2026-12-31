import { Slot } from '@radix-ui/react-slot';
import { cva, type VariantProps } from 'class-variance-authority';
import * as React from 'react';
import { installButtonSurface } from '~/lib/buttonSurface';
import { cn } from '~/lib/utils';

// Hover grows the button's surface (btn-surface in app.css: a ::after clone of
// its background, sized per hover by lib/buttonSurface.ts to fit the clip
// host) while the box and label stay put; press shrinks the whole button.
const buttonInteractive =
  'relative isolate btn-surface transform-gpu active:scale-[0.95]';

installButtonSurface();

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-button text-sm font-(--button-weight) transition-all disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg:not([class*='size-'])]:size-4 shrink-0 [&_svg]:shrink-0 outline-none focus-visible:border-ring focus-visible:ring-focus-halo focus-visible:ring-[3px] aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40 aria-invalid:border-destructive",
  {
    variants: {
      variant: {
        default:
          'bg-primary text-primary-foreground shadow-xs hover:bg-primary/90',
        destructive:
          'bg-destructive-fill text-fill-foreground shadow-xs hover:bg-destructive-fill/90 focus-visible:ring-destructive/20 dark:focus-visible:ring-destructive/40 dark:bg-destructive-fill/60',
        outline:
          'border bg-background shadow-md hover:bg-accent hover:text-accent-foreground dark:bg-input/85 dark:border-input dark:hover:bg-input/95 hover:shadow-lg',
        secondary:
          'bg-secondary text-secondary-foreground shadow-xs hover:bg-secondary/80',
        ghost:
          'hover:bg-accent hover:text-accent-foreground dark:hover:bg-accent/50',
        link: 'text-primary underline-offset-4 [text-decoration-line:var(--link-cue)] hover:underline',
      },
      size: {
        xs: 'h-6 rounded-button gap-1 px-2 text-xs has-[>svg]:px-1.5',
        sm: 'h-8 rounded-button gap-1.5 px-3 has-[>svg]:px-2.5',
        default: 'h-9 px-4 py-2 has-[>svg]:px-3',
        lg: 'h-10 rounded-button px-6 has-[>svg]:px-4',
        // Wrapped labels grow from the matching fixed height.
        content: 'h-auto min-h-9 px-4 py-2 whitespace-normal has-[>svg]:px-3',
        'content-sm':
          'h-auto min-h-8 gap-1.5 px-3 py-1 whitespace-normal has-[>svg]:px-2.5',
        'icon-2xs': 'size-5',
        'icon-xs': 'size-6',
        'icon-sm': 'size-8',
        icon: 'size-9',
        // Square below sm, text button from sm; callers hide the label below sm.
        'icon-mobile': 'size-9 px-0 sm:w-auto sm:px-3',
        'icon-mobile-sm': 'size-8 gap-1.5 px-0 sm:w-auto sm:px-2.5',
      },
      // 44px touch target below sm; brand wrappers turn it on.
      touch: { true: '', false: '' },
    },
    compoundVariants: [
      {
        size: ['xs', 'sm', 'default', 'lg'],
        touch: true,
        className: 'min-h-11 sm:min-h-0',
      },
      { size: 'content', touch: true, className: 'min-h-11 sm:min-h-9' },
      { size: 'content-sm', touch: true, className: 'min-h-11 sm:min-h-8' },
      { size: 'icon-sm', touch: true, className: 'size-11 sm:size-8' },
      { size: 'icon', touch: true, className: 'size-11 sm:size-9' },
      { size: 'icon-mobile', touch: true, className: 'size-11 sm:h-9' },
      { size: 'icon-mobile-sm', touch: true, className: 'size-11 sm:h-8' },
    ],
    defaultVariants: {
      variant: 'default',
      size: 'default',
      touch: false,
    },
  },
);

// Keycap badge for `hotkey`, drawn as a ::before pseudo-element so the
// button's children never change when the hotkey toggles (a remount between
// pointerdown and pointerup drops the click). The `/ ''` alt text keeps the
// key out of the button's accessible name; aria-keyshortcuts carries it.
const hotkeyBadge =
  "data-[hotkey]:before:content-[attr(data-hotkey)_/_''] data-[hotkey]:before:pointer-events-none data-[hotkey]:before:absolute data-[hotkey]:before:-top-1.5 data-[hotkey]:before:-left-1.5 data-[hotkey]:before:z-10 data-[hotkey]:before:inline-flex data-[hotkey]:before:h-4 data-[hotkey]:before:min-w-4 data-[hotkey]:before:select-none data-[hotkey]:before:items-center data-[hotkey]:before:justify-center data-[hotkey]:before:rounded data-[hotkey]:before:border data-[hotkey]:before:border-border data-[hotkey]:before:bg-base-300 data-[hotkey]:before:px-1 data-[hotkey]:before:font-sans data-[hotkey]:before:text-[10px] data-[hotkey]:before:font-semibold data-[hotkey]:before:leading-none data-[hotkey]:before:text-foreground data-[hotkey]:before:shadow-sm data-[hotkey]:before:[text-shadow:none]";

// Display glyphs to aria-keyshortcuts key names.
const KEY_NAMES: Record<string, string> = {
  '↵': 'Enter',
  '⏎': 'Enter',
  '⌫': 'Backspace',
  '⎋': 'Escape',
  '⇥': 'Tab',
  '␣': 'Space',
  '←': 'ArrowLeft',
  '→': 'ArrowRight',
  '↑': 'ArrowUp',
  '↓': 'ArrowDown',
};

function ariaKeyShortcut(hotkey: string): string | undefined {
  if (KEY_NAMES[hotkey]) return KEY_NAMES[hotkey];
  return /^[\x21-\x7e]+$/.test(hotkey) ? hotkey : undefined;
}

type ButtonProps = React.ComponentProps<'button'> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean;
    /** Keyboard shortcut shown as a keycap badge on the top-left corner. */
    hotkey?: string;
    /**
     * Native `title` hint for `hotkey`; defaults to
     * `Press <hotkey> for keyboard shortcut`. `null` omits it, e.g. when a
     * tooltip already wraps the button. A caller `title` always wins.
     */
    hotkeyTooltip?: string | null;
  };

function Button({
  className,
  variant,
  size,
  touch,
  asChild = false,
  hotkey,
  hotkeyTooltip,
  title,
  ...props
}: ButtonProps) {
  const Comp = asChild ? Slot : 'button';
  const hint =
    title ??
    (hotkey && hotkeyTooltip !== null
      ? (hotkeyTooltip ?? `Press ${hotkey} for keyboard shortcut`)
      : undefined);

  return (
    <Comp
      data-slot="button"
      data-hotkey={hotkey || undefined}
      aria-keyshortcuts={hotkey ? ariaKeyShortcut(hotkey) : undefined}
      title={hint}
      className={cn(
        buttonVariants({ variant, size, touch }),
        buttonInteractive,
        hotkeyBadge,
        className,
      )}
      {...props}
    />
  );
}

export { Button, buttonVariants };
export type { ButtonProps };
