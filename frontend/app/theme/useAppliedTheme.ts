import { useMemo, useSyncExternalStore, type CSSProperties } from 'react';

import {
  subscribeThemeInputs,
  viewerThemeInputs,
  type ViewerThemeInputs,
} from './inputs';
import type { ThemeId } from './registry';
import { resolveTheme } from './resolve';
import type { ResolvedTheme } from './types';

const SERVER_INPUTS: ViewerThemeInputs = {
  viewerTheme: null,
  orgThemesAllowed: true,
};

// A string compares by value, so an unchanged input never renders again.
const getSnapshot = (): string => JSON.stringify(viewerThemeInputs());
const getServerSnapshot = (): string => '';

/** The theme for `<html>`. The server and the hydrating render know no cookies; the head script has applied them. */
export function useAppliedTheme(): {
  resolved: ResolvedTheme;
  htmlProps: {
    'data-theme': ThemeId;
    'data-org-theme'?: '';
    style?: CSSProperties;
  };
} {
  const snapshot = useSyncExternalStore(
    subscribeThemeInputs,
    getSnapshot,
    getServerSnapshot,
  );
  return useMemo(() => {
    const inputs = snapshot
      ? (JSON.parse(snapshot) as ViewerThemeInputs)
      : SERVER_INPUTS;
    const resolved = resolveTheme({
      preview: undefined,
      orgTheme: null,
      ...inputs,
    });
    return {
      resolved,
      htmlProps: {
        'data-theme': resolved.id,
        ...(resolved.source === 'org' && { 'data-org-theme': '' as const }),
        ...(Object.keys(resolved.vars).length > 0 && {
          style: resolved.vars as CSSProperties,
        }),
      },
    };
  }, [snapshot]);
}
