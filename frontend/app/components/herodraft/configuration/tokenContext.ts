import { createContext, use } from 'react';
import type { DraftDispatchToken } from './tokens';

export const DraftDispatchTokenContext =
  createContext<DraftDispatchToken | null>(null);

/** The accepted identity the surrounding draft content was rendered for. */
export function useDraftDispatchToken(): DraftDispatchToken | null {
  return use(DraftDispatchTokenContext);
}
