import { clsx, type ClassValue } from 'clsx';
import { extendTailwindMerge } from 'tailwind-merge';

// Names from app.css that tailwind-merge would read as colors or not at all.
const twMerge = extendTailwindMerge({
  extend: {
    theme: {
      radius: ['button', 'card', 'section'],
      font: ['heading'],
      shadow: ['elevated', 'brand-lift'],
    },
  },
});

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
