// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  entity: vi.fn<() => Promise<unknown>>(),
  warm: vi.fn<(client: unknown, orgId: unknown) => Promise<void>>(),
  queryClient: { setQueryData: vi.fn() },
}));
vi.mock('~/root', () => ({ queryClient: h.queryClient }));
vi.mock('~/theme/warm', () => ({ warmOrgTheme: h.warm }));
vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  fetchOrganization: h.entity,
  fetchLeague: h.entity,
  getEvent: h.entity,
  fetchTournament: h.entity,
}));

import api from '~/components/api/axios';
import { clientLoader as event } from '../event';
import { clientLoader as league } from '../league';
import { clientLoader as organization } from '../organization';
import { clientLoader as rollCall } from '../rollcall';
import { clientLoader as series } from '../series';
import { clientLoader as tournament } from '../tournament';

const ORG = 11;
const ID = 7;

const LOADERS = {
  organization: [organization, { pk: ORG }, 'organizationId', ORG],
  league: [league, { pk: ID, organization: { pk: ORG } }, 'leagueId', ID],
  event: [event, { id: ID, organization: ORG }, 'eventId', ID],
  'roll call': [rollCall, { id: ID, organization: ORG }, 'eventId', ID],
  tournament: [tournament, { pk: ID, organization_pk: ORG }, 'pk', ID],
  series: [series, { id: ID, organization: ORG }, 'repeaterId', ID],
} as const;

beforeEach(() => {
  h.entity.mockReset();
  h.warm.mockReset().mockResolvedValue(undefined);
  vi.spyOn(api, 'get').mockImplementation(async () => ({
    data: await h.entity(),
  }));
});

describe.each(Object.entries(LOADERS))(
  '%s clientLoader',
  (_name, [loader, entity, param, id]) => {
    const load = () =>
      (loader as unknown as (args: object) => Promise<object>)({
        params: { [param]: String(id) },
      });

    it('waits for the theme of its organization', async () => {
      h.entity.mockResolvedValue(entity);
      let ready!: () => void;
      h.warm.mockReturnValue(new Promise((resolve) => (ready = resolve)));
      let settled = false;
      const result = load().finally(() => (settled = true));
      await new Promise((resolve) => setTimeout(resolve, 0));
      expect(h.warm).toHaveBeenCalledExactlyOnceWith(h.queryClient, ORG);
      expect(settled).toBe(false);
      ready();
      expect(Object.values(await result)).toEqual([entity]);
    });

    it('answers with nothing when its entity fails', async () => {
      h.entity.mockRejectedValue(new Error('nope'));
      expect(Object.values(await load())).toEqual([null]);
    });
  },
);
