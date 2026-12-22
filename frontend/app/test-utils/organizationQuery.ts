import type { QueryClient } from '@tanstack/react-query';
import { organizationQueryKey } from '~/components/organization/hooks/useOrganization';
import {
  OrganizationSchema,
  type OrganizationType,
} from '~/components/organization/schemas';

/** A schema-complete organization; `overrides` win over the schema defaults. */
export function testOrganization(
  overrides: Partial<OrganizationType> & { pk: number },
): OrganizationType {
  return {
    ...OrganizationSchema.parse({ name: 'Org', ...overrides }),
    ...overrides,
  };
}

/**
 * Puts `organization` in the cache useOrganization() reads, as the organization
 * route's loader does in the app, so org settings sections render without fetching it.
 */
export function seedOrganizationQuery(
  client: QueryClient,
  organization: OrganizationType,
): void {
  if (organization.pk == null) {
    throw new Error('seedOrganizationQuery needs an organization with a pk');
  }
  const key = organizationQueryKey(organization.pk);
  client.setQueryDefaults(key, { staleTime: Infinity });
  client.setQueryData(key, organization);
}
