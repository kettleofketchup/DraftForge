import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';
import {
  getPendingSurveys,
  getSurveyInvitation,
  postSurveySubmission,
  putSurveyDraft,
} from '../api';
import { invitation, invitationId, revisionId } from './fixtures';
const { get, put, post } = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  post: vi.fn(),
}));
vi.mock('~/components/api/axios', () => ({ default: { get, put, post } }));
beforeEach(() => vi.resetAllMocks());
describe('private survey API contracts', () => {
  it('parses the pending list even when delivery did not succeed', async () => {
    get.mockResolvedValue({ data: [invitation()] });
    expect(await getPendingSurveys()).toEqual([invitation()]);
    expect(get.mock.calls[0][0]).toBe('/surveys/me/');
  });
  it('parses invitation detail and propagates cancellation', async () => {
    get.mockResolvedValue({ data: invitation() });
    const signal = new AbortController().signal;
    expect(await getSurveyInvitation(invitationId, signal)).toEqual(
      invitation(),
    );
    expect(get).toHaveBeenCalledWith(`/surveys/invitations/${invitationId}/`, {
      signal,
      sensitiveData: true,
    });
  });
  it('saves incomplete drafts and parses their receipt', async () => {
    const body = { revision_id: revisionId, answers: {} };
    put.mockResolvedValue({ data: { ...body, version: 1 } });
    expect(await putSurveyDraft(invitationId, body)).toEqual({
      ...body,
      version: 1,
    });
    expect(put).toHaveBeenCalledWith(
      `/surveys/invitations/${invitationId}/draft/`,
      body,
      { sensitiveData: true },
    );
  });
  it('accepts an idempotent final receipt', async () => {
    post.mockResolvedValue({ data: { status: 'already_submitted' } });
    const body = { revision_id: revisionId, answers: {}, confirmed: true };
    expect(await postSurveySubmission(invitationId, body)).toEqual({
      status: 'already_submitted',
    });
    expect(post).toHaveBeenCalledWith(
      `/surveys/invitations/${invitationId}/submit/`,
      body,
      { sensitiveData: true },
    );
  });
  it.each(['pending', 'detail', 'draft', 'submit'])(
    'rejects malformed %s bodies',
    async (kind) => {
      get.mockResolvedValue({ data: kind === 'pending' ? [{}] : {} });
      put.mockResolvedValue({ data: {} });
      post.mockResolvedValue({ data: { status: 'ok' } });
      const calls = {
        pending: () => getPendingSurveys(),
        detail: () => getSurveyInvitation(invitationId),
        draft: () =>
          putSurveyDraft(invitationId, {
            revision_id: revisionId,
            answers: {},
          }),
        submit: () =>
          postSurveySubmission(invitationId, {
            revision_id: revisionId,
            answers: {},
            confirmed: true,
          }),
      };
      await expect(calls[kind as keyof typeof calls]()).rejects.toBeInstanceOf(
        ZodError,
      );
    },
  );
});
