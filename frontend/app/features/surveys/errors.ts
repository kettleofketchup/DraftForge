import { ZodError } from 'zod';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';

const log = getLogger('surveys');
export function surveyErrorMessage(error: unknown): string {
  if (error instanceof ZodError) {
    log.error('survey_contract_invalid');
    return 'The survey response could not be read. Please reload or contact support.';
  }
  return (
    extractApiError(error) ??
    'Unable to complete this request. Your answers remain on this page. Please try again.'
  );
}
