// GENERATED FILE - DO NOT EDIT.
// Source: backend/surveys/api_schemas.py
// Regenerate with: just py::gen-surveys-api
import { z } from 'zod';

export const ChoiceOptionSchema = z
  .object({ id: z.string().uuid(), label: z.string().min(1).max(200) })
  .strict();
export type ChoiceOption = z.infer<typeof ChoiceOptionSchema>;

export const DeliveryRecordSchema = z
  .object({
    delivery_id: z.string().uuid(),
    connection_id: z.number().int(),
    config_version: z.number().int(),
    state: z.string(),
    reason: z.string(),
  })
  .strict();
export type DeliveryRecord = z.infer<typeof DeliveryRecordSchema>;

export const DraftRequestSchema = z
  .object({
    answers: z.record(
      z.string(),
      z.union([z.string(), z.number().int(), z.array(z.string())]),
    ),
    revision_id: z.string().uuid(),
  })
  .strict();
export type DraftRequest = z.infer<typeof DraftRequestSchema>;

export const DraftResultSchema = z
  .object({
    revision_id: z.string().uuid(),
    answers: z.record(
      z.string(),
      z.union([z.string(), z.number().int(), z.array(z.string())]),
    ),
    version: z.number().int(),
  })
  .strict();
export type DraftResult = z.infer<typeof DraftResultSchema>;

export const EventSelectionBodySchema = z
  .object({ template_ids: z.array(z.string().uuid()) })
  .strict();
export type EventSelectionBody = z.infer<typeof EventSelectionBodySchema>;

export const FutureInvitationsBodySchema = z
  .object({ enabled: z.boolean() })
  .strict();
export type FutureInvitationsBody = z.infer<typeof FutureInvitationsBodySchema>;

export const QuestionSummarySchema = z
  .object({
    question_id: z.string().uuid(),
    answered_count: z.number().int(),
    distribution: z.record(z.string(), z.number().int()),
  })
  .strict();
export type QuestionSummary = z.infer<typeof QuestionSummarySchema>;

export const ResumeSurveyExportBodySchema = z
  .object({ expected_config_version: z.number().int().gte(1) })
  .strict();
export type ResumeSurveyExportBody = z.infer<
  typeof ResumeSurveyExportBodySchema
>;

export const SubmissionResultSchema = z
  .object({ status: z.enum(['submitted', 'already_submitted']) })
  .strict();
export type SubmissionResult = z.infer<typeof SubmissionResultSchema>;

export const SubmitRequestSchema = z
  .object({
    answers: z.record(
      z.string(),
      z.union([z.string(), z.number().int(), z.array(z.string())]),
    ),
    revision_id: z.string().uuid(),
    confirmed: z.boolean(),
  })
  .strict();
export type SubmitRequest = z.infer<typeof SubmitRequestSchema>;

export const SurveyDeliveriesPageSchema = z
  .object({
    deliveries: z.array(DeliveryRecordSchema),
    next_cursor: z.union([z.string().uuid(), z.null()]),
  })
  .strict();
export type SurveyDeliveriesPage = z.infer<typeof SurveyDeliveriesPageSchema>;

export const SurveyEmptySchema = z.object({}).strict();
export type SurveyEmpty = z.infer<typeof SurveyEmptySchema>;

export const SurveyErrorSchema = z.object({ code: z.string() }).strict();
export type SurveyError = z.infer<typeof SurveyErrorSchema>;

export const SurveyMutationResultSchema = z
  .object({ status: z.literal('updated') })
  .strict();
export type SurveyMutationResult = z.infer<typeof SurveyMutationResultSchema>;

export const SurveyPageQuerySchema = z
  .object({
    cursor: z.union([z.string().uuid(), z.null()]),
    limit: z.number().int().gte(1).lte(100),
  })
  .strict();
export type SurveyPageQuery = z.infer<typeof SurveyPageQuerySchema>;

export const SurveyQuestionSchema = z
  .object({
    id: z.string().uuid(),
    type: z.enum([
      'short_text',
      'long_text',
      'single_choice',
      'multiple_choice',
      'rating',
    ]),
    label: z.string().min(1).max(500),
    description: z.string().max(2000),
    required: z.boolean(),
    options: z.array(ChoiceOptionSchema).max(50).optional(),
  })
  .strict();
export type SurveyQuestion = z.infer<typeof SurveyQuestionSchema>;

export const QuestionnaireBodySchema = z
  .object({
    title: z.string().min(1).max(200),
    description: z.string().max(2000),
    questions: z.array(SurveyQuestionSchema).min(1).max(50),
  })
  .strict();
export type QuestionnaireBody = z.infer<typeof QuestionnaireBodySchema>;

export const EventRevisionBodySchema = z
  .object({
    questionnaire: QuestionnaireBodySchema,
    expected_revision: z.string().uuid(),
    semantic_change_ids: z
      .array(z.string().uuid())
      .refine(
        (arr) => arr.every((item, i) => arr.indexOf(item) == i),
        'All items must be unique!',
      )
      .optional(),
  })
  .strict();
export type EventRevisionBody = z.infer<typeof EventRevisionBodySchema>;

export const InvitationResultSchema = z
  .object({
    invitation_id: z.string().uuid(),
    event_name: z.string(),
    template_title: z.string(),
    revision_id: z.string().uuid(),
    questionnaire: QuestionnaireBodySchema,
    state: z.string(),
    closes_at: z.union([z.string().datetime({ offset: true }), z.null()]),
    submitted: z.boolean(),
    can_respond: z.boolean(),
    external_delivery_configured: z.boolean(),
    draft: z.union([DraftResultSchema, z.null()]),
  })
  .strict();
export type InvitationResult = z.infer<typeof InvitationResultSchema>;

export const ResponseRecordSchema = z
  .object({
    response_id: z.string().uuid(),
    revision_id: z.string().uuid(),
    questionnaire: QuestionnaireBodySchema,
    answers: z.record(
      z.string(),
      z.union([z.string(), z.number().int(), z.array(z.string())]),
    ),
    event_name: z.string(),
    template_title: z.string(),
  })
  .strict();
export type ResponseRecord = z.infer<typeof ResponseRecordSchema>;

export const RevisionSummarySchema = z
  .object({
    revision_id: z.string().uuid(),
    questionnaire: QuestionnaireBodySchema,
    response_count: z.number().int(),
    questions: z.array(QuestionSummarySchema),
  })
  .strict();
export type RevisionSummary = z.infer<typeof RevisionSummarySchema>;

export const SurveyInstanceResultSchema = z
  .object({
    id: z.string().uuid(),
    template_id: z.string().uuid(),
    event_name: z.string(),
    template_title: z.string(),
    revision_id: z.string().uuid(),
    questionnaire: QuestionnaireBodySchema,
    state: z.string(),
    selection_active: z.boolean(),
    future_invitations: z.boolean(),
  })
  .strict();
export type SurveyInstanceResult = z.infer<typeof SurveyInstanceResultSchema>;

export const EventSurveysResultSchema = z
  .object({
    event_id: z.number().int(),
    template_ids: z.array(z.string().uuid()),
    selection_editable: z.boolean(),
    selection_lock_reason: z.union([z.literal('delivery_started'), z.null()]),
    surveys: z.array(SurveyInstanceResultSchema),
  })
  .strict();
export type EventSurveysResult = z.infer<typeof EventSurveysResultSchema>;

export const SurveyResultsPageSchema = z
  .object({
    responses: z.array(ResponseRecordSchema),
    next_cursor: z.union([z.string().uuid(), z.null()]),
  })
  .strict();
export type SurveyResultsPage = z.infer<typeof SurveyResultsPageSchema>;

export const SurveySummarySchema = z
  .object({
    response_count: z.number().int(),
    invitation_count: z.number().int(),
    completion_count: z.number().int(),
    invitation_states: z.record(z.string(), z.number().int()),
    reminder_states: z.record(z.string(), z.number().int()),
    export_states: z.record(z.string(), z.number().int()),
    revisions: z.array(RevisionSummarySchema),
  })
  .strict();
export type SurveySummary = z.infer<typeof SurveySummarySchema>;

export const SurveyTimingSchema = z
  .object({
    delay_seconds: z.number().int().gte(0).lte(2592000),
    window_seconds: z.number().int().gte(86400).lte(7776000),
    reminder_after_seconds: z.union([z.number().int().gt(0), z.null()]),
  })
  .strict();
export type SurveyTiming = z.infer<typeof SurveyTimingSchema>;

export const TemplateArchiveBodySchema = z
  .object({ expected_version: z.number().int().gte(0) })
  .strict();
export type TemplateArchiveBody = z.infer<typeof TemplateArchiveBodySchema>;

export const TemplatePublishBodySchema = z
  .object({
    questionnaire: QuestionnaireBodySchema,
    audience: z.enum(['attendees', 'staff', 'both']),
    timing: SurveyTimingSchema,
    enabled: z.boolean(),
    default_selected: z.boolean(),
    export_connection_id: z.union([z.number().int().gte(1), z.null()]),
    expected_version: z.union([z.number().int().gte(0), z.null()]),
    semantic_change_ids: z
      .array(z.string().uuid())
      .refine(
        (arr) => arr.every((item, i) => arr.indexOf(item) == i),
        'All items must be unique!',
      )
      .optional(),
  })
  .strict();
export type TemplatePublishBody = z.infer<typeof TemplatePublishBodySchema>;

export const TemplateResultSchema = z
  .object({
    id: z.string().uuid(),
    version: z.number().int(),
    revision_id: z.string().uuid(),
    questionnaire: QuestionnaireBodySchema,
    audience: z.enum(['attendees', 'staff', 'both']),
    timing: SurveyTimingSchema,
    enabled: z.boolean(),
    default_selected: z.boolean(),
    archived: z.boolean(),
    export_connection_id: z.union([z.number().int(), z.null()]),
    edit_scope: z.literal('future_instances'),
  })
  .strict();
export type TemplateResult = z.infer<typeof TemplateResultSchema>;

export const SurveyApiSchema = z
  .object({
    draft_request: DraftRequestSchema,
    submit_request: SubmitRequestSchema,
    draft_result: DraftResultSchema,
    submission_result: SubmissionResultSchema,
    invitation_result: InvitationResultSchema,
    pending_result: z.array(InvitationResultSchema),
    template_publish_body: TemplatePublishBodySchema,
    template_archive_body: TemplateArchiveBodySchema,
    template_result: TemplateResultSchema,
    template_list: z.array(TemplateResultSchema),
    selection_body: EventSelectionBodySchema,
    event_result: EventSurveysResultSchema,
    instance_result: SurveyInstanceResultSchema,
    revision_body: EventRevisionBodySchema,
    future_invitations_body: FutureInvitationsBodySchema,
    results: SurveyResultsPageSchema,
    summary: SurveySummarySchema,
    deliveries: SurveyDeliveriesPageSchema,
    resume_body: ResumeSurveyExportBodySchema,
    page_query: SurveyPageQuerySchema,
    empty: SurveyEmptySchema,
    mutation_result: SurveyMutationResultSchema,
    error: SurveyErrorSchema,
  })
  .strict();
export type SurveyApi = z.infer<typeof SurveyApiSchema>;
