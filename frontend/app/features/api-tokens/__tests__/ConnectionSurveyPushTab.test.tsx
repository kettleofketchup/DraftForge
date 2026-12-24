// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useForm } from 'react-hook-form';
import { afterEach, expect, it } from 'vitest';
import { Form } from '~/components/ui/form';
import { ConnectionSurveyPushTab } from '../ConnectionSurveyPushTab';
import {
  connectionFormDefaults,
  type ApiConnection,
  type ConnectionForm,
} from '../connectionSchemas';
import { apiConnection } from './connectionFixtures';
function Harness({ saved = null }: { saved?: ApiConnection | null }) {
  const form = useForm<ConnectionForm>({
    defaultValues: connectionFormDefaults(),
  });
  return (
    <form data-testid="host">
      <Form {...form}>
        <ConnectionSurveyPushTab form={form} saved={saved} readOnly={false} />
      </Form>
    </form>
  );
}
afterEach(cleanup);
it('shows the writer unavailability reason and a disabled off switch without nesting forms', () => {
  const view = render(
    <Harness saved={apiConnection({ survey_export_available: false })} />,
  );
  const toggle = screen.getByTestId('api-connection-survey-push-enabled');
  expect(toggle).toBeDisabled();
  expect(toggle).toHaveAttribute('aria-checked', 'false');
  expect(
    screen.getAllByText(/durable receiver storage/).length,
  ).toBeGreaterThan(0);
  expect(view.container.querySelectorAll('form')).toHaveLength(1);
  expect(screen.queryByText(/dfk_/)).toBeNull();
});
it('keeps the new direction off until explicitly enabled with confirmed capability', () => {
  render(<Harness saved={apiConnection({ survey_export_available: true })} />);
  const toggle = screen.getByTestId('api-connection-survey-push-enabled');
  expect(toggle).toHaveAttribute('aria-checked', 'false');
  fireEvent.click(toggle);
  expect(toggle).toHaveAttribute('aria-checked', 'true');
  expect(screen.queryByText(/unavailable/)).toBeNull();
});
