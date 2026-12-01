// @vitest-environment jsdom
import { replayIntegration } from '@sentry-internal/replay';
import { init } from '@sentry/browser';
import { act, render } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { SurveyAccess } from '../components/SurveyAccess';
import { SurveyAnswers, SurveyReview } from '../components/SurveyReview';
import { invitation, invitationId, questionIds } from './fixtures';

it('excludes private survey DOM from real replay snapshots and mutations without masking public text', async () => {
  useUserStore.setState({
    hasHydrated: true,
    currentUserStatus: 'resolved',
    currentUser: { pk: 11 } as UserType,
  });
  const answers = { [questionIds[0]]: 'SYNTHETIC_PRIVATE_ANSWER' };
  const view = (updated = false) => (
    <MemoryRouter>
      <p>{updated ? 'Public mutation control' : 'Public replay control'}</p>
      <SurveyAccess>
        {() => (
          <>
            <a href={`/surveys/${invitationId}`}>Private invitation details</a>
            <SurveyReview
              invitation={invitation()}
              answers={answers}
              pending={false}
              onBack={() => undefined}
              onConfirm={() => undefined}
            />
            {updated && (
              <section>
                <h2>Private recovery details</h2>
                <SurveyAnswers
                  invitation={invitation()}
                  answers={{ [questionIds[0]]: 'SYNTHETIC_STALE_ANSWER' }}
                />
                <p role="alert">SYNTHETIC_PRIVATE_ERROR</p>
              </section>
            )}
          </>
        )}
      </SurveyAccess>
    </MemoryRouter>
  );
  const rendered = render(view());
  const envelopes: unknown[] = [];
  // jsdom runs in Node; use the SDK's supported browser-with-Node environment.
  vi.stubGlobal(
    'process',
    Object.assign(Object.create(process), { type: 'renderer' }),
  );
  const replay = replayIntegration({
    maskAllText: false,
    blockAllMedia: false,
    useCompression: false,
    minReplayDuration: 0,
    stickySession: false,
  });
  const client = init({
    dsn: 'https://public@example.invalid/1',
    defaultIntegrations: false,
    integrations: [replay],
    replaysSessionSampleRate: 1,
    replaysOnErrorSampleRate: 1,
    transport: () => ({
      send: async (envelope) => {
        envelopes.push(envelope);
        return { statusCode: 200 };
      },
      flush: async () => true,
    }),
  });
  try {
    await act(async () => {
      rendered.rerender(view(true));
    });
    await replay.flush();
    const recordings = envelopes.flatMap((envelope) =>
      (envelope as [unknown, [{ type: string }, unknown][]])[1]
        .filter(([header]) => header.type === 'replay_recording')
        .map(([, payload]) => String(payload)),
    );
    expect(recordings.length).toBeGreaterThan(0);
    const recorded = recordings.join('\n');
    expect(recorded).toContain('Public replay control');
    expect(recorded).toContain('Public mutation control');
    for (const secret of [
      ...Object.values(answers),
      'SYNTHETIC_STALE_ANSWER',
      'SYNTHETIC_PRIVATE_ERROR',
      'Private invitation details',
      'Private recovery details',
      invitationId,
    ]) {
      expect(recorded).not.toContain(secret);
    }
  } finally {
    await replay.stop();
    await client?.close();
    vi.unstubAllGlobals();
  }
});
