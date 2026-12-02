import { createContext, use, type ReactNode } from 'react';
import { DOTA_PRESENTATION } from './dota';
import type { HeroDraftPresentation } from './types';

const HeroDraftPresentationContext = createContext(DOTA_PRESENTATION);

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
  return use(HeroDraftPresentationContext);
}
