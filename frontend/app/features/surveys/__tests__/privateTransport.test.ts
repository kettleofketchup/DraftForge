// @vitest-environment jsdom
import { AxiosError } from 'axios';
import { afterEach, expect, it, vi } from 'vitest';
import api from '~/components/api/axios';
import { Sentry } from '~/lib/sentry';
import {
  getPendingSurveys,
  getSurveyInvitation,
  postSurveySubmission,
  putSurveyDraft,
} from '../api';
import { invitationId, questionIds, revisionId } from './fixtures';
vi.mock('~/lib/sentry', () => ({ Sentry: { captureException: vi.fn() } }));
const adapter = api.defaults.adapter;
afterEach(() => {
  api.defaults.adapter = adapter;
  vi.clearAllMocks();
});
it.each(['pending', 'detail', 'draft', 'submit'])(
  'never reports private %s transport errors with request or response contents',
  async (kind) => {
    api.defaults.adapter = async (config) => {
      throw new AxiosError('private transport error', 'ERR_NETWORK', config);
    };
    const body = {
      revision_id: revisionId,
      answers: { [questionIds[0]]: 'Private answer' },
      confirmed: true,
    };
    const calls = {
      pending: () => getPendingSurveys(),
      detail: () => getSurveyInvitation(invitationId),
      draft: () => putSurveyDraft(invitationId, body),
      submit: () => postSurveySubmission(invitationId, body),
    };
    await expect(calls[kind as keyof typeof calls]()).rejects.toBeInstanceOf(
      AxiosError,
    );
    expect(Sentry.captureException).not.toHaveBeenCalled();
  },
);
