import { expect, it } from 'vitest';
import { connectionDirections } from '../apiConnectionColumns';
import {
  buildConnectionCreate,
  buildConnectionPatch,
  connectionFormDefaults,
  ConnectionFormSchema,
  connectionFormValues,
  ConnectionSchema,
} from '../connectionSchemas';
import { apiConnection as connection } from './connectionFixtures';
it('labels survey-only connections without inventing MMR or promotion directions', () => {
  expect(
    connectionDirections(connection({ survey_push_enabled: true })),
  ).toEqual(['Survey push']);
});
it('preserves independent survey direction and path, off by default', () => {
  const defaults = connectionFormDefaults();
  expect(defaults).toHaveProperty('survey_push_enabled', false);
  const values = {
    ...defaults,
    name: 'Adapter',
    survey_push_config: { path: '/surveys', remote_organization_id: '7' },
  };
  expect(buildConnectionCreate(values)).toMatchObject({
    survey_push_config: values.survey_push_config,
  });
});
it('cannot turn on survey push without a server-confirmed writer', () => {
  const saved = ConnectionSchema.parse({
    ...connection(),
    survey_export_available: false,
    survey_push_enabled: false,
    survey_push_config: { path: '/surveys', remote_organization_id: null },
  });
  const values = { ...connectionFormValues(saved), survey_push_enabled: true };
  expect(ConnectionFormSchema(saved).safeParse(values).success).toBe(false);
  expect(
    buildConnectionPatch(saved, {
      ...connectionFormValues(saved),
      name: 'Renamed',
    }),
  ).not.toHaveProperty('survey_push_enabled');
});
