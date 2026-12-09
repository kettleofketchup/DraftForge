import { render, type RenderOptions } from '@testing-library/react';
import type { ComponentType, ReactElement, ReactNode } from 'react';
import fixture from '../../../../../backend/draft/tests/fixtures/configuration_full_state.json';
import type { DraftConfiguration } from '../configuration/schemas.generated';
import { DraftDispatchTokenContext } from '../configuration/tokenContext';
import type { DraftDispatchToken } from '../configuration/tokens';
import {
  DOTA_PRESENTATION,
  HeroDraftPresentationProvider,
  type HeroDraftPresentation,
} from '../presentation';
import type { HeroDraft } from '../types';

export const ACCEPTED_DOTA_CONFIG = fixture.draft_config as DraftConfiguration;

/** Store fields for a draft accepted under the shipped Dota v1 snapshot. */
export function acceptedDraftState(draft: HeroDraft) {
  return {
    draft: {
      ...draft,
      draft_config: ACCEPTED_DOTA_CONFIG,
      configuration_revision: 1,
    },
    compatibility: {
      status: 'supported' as const,
      config: ACCEPTED_DOTA_CONFIG,
    },
    _currentDraftId: draft.id,
  };
}

export const TEST_DISPATCH_TOKEN: DraftDispatchToken = {
  draft_id: 7,
  connection_generation: 0,
  acceptance_generation: 0,
  configuration_revision: 1,
};

/** Providers supported content would supply around catalog-dependent components. */
export function SupportedTestProviders({
  children,
  presentation = DOTA_PRESENTATION,
  token = TEST_DISPATCH_TOKEN,
}: {
  children: ReactNode;
  presentation?: HeroDraftPresentation;
  token?: DraftDispatchToken | null;
}) {
  return (
    <DraftDispatchTokenContext value={token}>
      <HeroDraftPresentationProvider value={presentation}>
        {children}
      </HeroDraftPresentationProvider>
    </DraftDispatchTokenContext>
  );
}

export function renderSupported(ui: ReactElement, options: RenderOptions = {}) {
  const Inner = (options.wrapper ??
    (({ children }) => <>{children}</>)) as ComponentType<{
    children: ReactNode;
  }>;
  return render(ui, {
    ...options,
    wrapper: ({ children }) => (
      <SupportedTestProviders>
        <Inner>{children}</Inner>
      </SupportedTestProviders>
    ),
  });
}
