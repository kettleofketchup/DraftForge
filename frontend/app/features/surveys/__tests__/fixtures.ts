import type { InvitationResult } from '../api.generated';

export const invitationId = '10000000-0000-4000-8000-000000000001';
export const revisionId = '20000000-0000-4000-8000-000000000001';
export const questionIds = [1, 2, 3, 4, 5].map(
  (n) => `30000000-0000-4000-8000-00000000000${n}`,
);
export const optionId = '40000000-0000-4000-8000-000000000001';
export function invitation(
  overrides: Partial<InvitationResult> = {},
): InvitationResult {
  return {
    invitation_id: invitationId,
    event_name: 'Community event',
    template_title: 'Event feedback',
    revision_id: revisionId,
    state: 'open',
    closes_at: null,
    submitted: false,
    can_respond: true,
    external_delivery_configured: true,
    draft: null,
    questionnaire: {
      title: 'Event feedback',
      description: 'Tell us about the event.',
      questions: [
        {
          id: questionIds[0],
          type: 'short_text',
          label: 'Highlight',
          description: '',
          required: true,
          options: [],
        },
        {
          id: questionIds[1],
          type: 'long_text',
          label: 'Comments',
          description: '',
          required: false,
          options: [],
        },
        {
          id: questionIds[2],
          type: 'single_choice',
          label: 'Format',
          description: '',
          required: false,
          options: [{ id: optionId, label: 'Teams' }],
        },
        {
          id: questionIds[3],
          type: 'multiple_choice',
          label: 'Favorites',
          description: '',
          required: false,
          options: [{ id: optionId, label: 'Draft' }],
        },
        {
          id: questionIds[4],
          type: 'rating',
          label: 'Rating',
          description: 'One to five',
          required: false,
          options: [],
        },
      ],
    },
    ...overrides,
  };
}
