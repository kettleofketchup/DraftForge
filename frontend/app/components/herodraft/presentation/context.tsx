import { createContext, use, type ReactNode } from 'react';
import type { HeroDraftPresentation } from './types';

const HeroDraftPresentationContext =
  createContext<HeroDraftPresentation | null>(null);

export function HeroDraftPresentationProvider({
  value,
  children,
}: {
  value: HeroDraftPresentation;
  children: ReactNode;
}) {
  return (
    <HeroDraftPresentationContext value={value}>
      {children}
    </HeroDraftPresentationContext>
  );
}

export function useHeroDraftPresentation(): HeroDraftPresentation {
  const presentation = use(HeroDraftPresentationContext);
  if (!presentation)
    throw new Error('Hero draft presentation requires supported content');
  return presentation;
}
