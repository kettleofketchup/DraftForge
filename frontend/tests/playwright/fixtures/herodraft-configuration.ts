import { expect, type BrowserContext } from '@playwright/test';
import {
  DraftConfigurationSchema,
  type DraftConfiguration,
} from '../../../app/components/herodraft/configuration/schemas.generated';
import { HeroDraftSchema } from '../../../app/components/herodraft/schemas';
import type { HeroDraft } from '../../../app/components/herodraft/types';
import { loginAsUser } from './auth';
import { API_URL, BASE_URL } from './base-url';
import { patchWithCsrf, postWithCsrf } from './events';
import { test as base } from './external-apis';

export type ConfiguredDraft = HeroDraft & { draft_config: DraftConfiguration };
const ConfiguredDraftSchema = HeroDraftSchema.extend({
  draft_config: DraftConfigurationSchema,
});

export type ScenarioKind =
  | 'supported'
  | 'deadlock_supported'
  | 'deadlock_preset_controls'
  | 'deadlock_collision'
  | 'missing_config'
  | 'malformed_config'
  | 'unknown_config'
  | 'revision_reset';

export interface ConfigurationScenario {
  kind: ScenarioKind;
  synthetic_only: boolean;
  event_id: number;
  tournament_id: number;
  game_id: number;
  draft_id: null;
  draft_config: DraftConfiguration | null;
  configuration_revision: number;
  staff_id: number;
  org_id: number;
  /** Set only for `deadlock_preset_controls`. */
  org_admin_id: number | null;
  repeater_id: number | null;
  five_player_event_id: number | null;
  captain_ids: [number, number];
  member_ids: number[];
  selection: Record<string, unknown> | null;
  cleanup_token: string;
}

export async function productPost(
  context: BrowserContext,
  path: string,
  body?: Record<string, unknown>,
): Promise<ConfiguredDraft> {
  const response = await postWithCsrf(context, `${API_URL}${path}`, body);
  expect(response.ok(), await response.text()).toBe(true);
  return ConfiguredDraftSchema.parse(await response.json());
}

export async function createConfigurationDraft(
  context: BrowserContext,
  scenario: ConfigurationScenario,
): Promise<ConfiguredDraft> {
  await loginAsUser(context, scenario.staff_id);
  return productPost(context, `/games/${scenario.game_id}/create-herodraft/`);
}

export async function startConfigurationDraft(
  context: BrowserContext,
  scenario: ConfigurationScenario,
  draft: ConfiguredDraft,
): Promise<ConfiguredDraft> {
  const path = `/herodraft/${draft.id}`;
  for (const captain of scenario.captain_ids) {
    await loginAsUser(context, captain);
    await productPost(context, `${path}/set-ready/`);
  }
  const rolled = await productPost(context, `${path}/trigger-roll/`);
  const winner = rolled.roll_winner!.captain!.pk;
  const loser = scenario.captain_ids.find((id) => id !== winner)!;
  await loginAsUser(context, winner);
  await productPost(context, `${path}/submit-choice/`, {
    choice_type: 'pick_order',
    value: 'first',
  });
  await loginAsUser(context, loser);
  return productPost(context, `${path}/submit-choice/`, {
    choice_type: 'side',
    value: 'radiant',
  });
}

export async function configureScenarioEvent(
  context: BrowserContext,
  scenario: ConfigurationScenario,
): Promise<void> {
  await loginAsUser(context, scenario.staff_id);
  const response = await patchWithCsrf(
    context,
    `${API_URL}/events/${scenario.event_id}/`,
    { hero_draft_config: scenario.selection, auto_create_hero_drafts: true },
  );
  expect(response.ok(), await response.text()).toBe(true);
}

export const test = base.extend<{
  actor: BrowserContext;
  configurationScenario: (kind: ScenarioKind) => Promise<ConfigurationScenario>;
  captainConnections: (
    scenario: ConfigurationScenario,
    draft: ConfiguredDraft,
  ) => Promise<void>;
}>({
  // Switches identities with login-as, so it must never share a cookie jar
  // with a live page: a page response for a replaced session clears it.
  actor: async ({ browser }, use) => {
    const actor = await browser.newContext({ ignoreHTTPSErrors: true });
    await use(actor);
    await actor.close();
  },
  captainConnections: async ({ browser }, use) => {
    const contexts: BrowserContext[] = [];
    await use(async (scenario, draft) => {
      for (const captain of scenario.captain_ids) {
        const context = await browser.newContext({ ignoreHTTPSErrors: true });
        contexts.push(context);
        await loginAsUser(context, captain);
        const page = await context.newPage();
        await page.goto(BASE_URL);
        await page.evaluate(async (id) => {
          await new Promise<void>((resolve, reject) => {
            const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
            const socket = new WebSocket(
              `${protocol}//${location.host}/api/herodraft/${id}/`,
            );
            socket.onerror = () =>
              reject(new Error('captain WebSocket failed'));
            socket.onmessage = (event) => {
              if (JSON.parse(event.data).type === 'initial_state') {
                socket.send(JSON.stringify({ type: 'heartbeat' }));
                setInterval(() => {
                  if (socket.readyState === WebSocket.OPEN)
                    socket.send(JSON.stringify({ type: 'heartbeat' }));
                }, 3000);
                resolve();
              }
            };
          });
        }, draft.id);
      }
    });
    for (const context of contexts) await context.close();
  },
  configurationScenario: async ({ context }, use) => {
    const scenarios: ConfigurationScenario[] = [];
    await use(async (kind) => {
      const response = await context.request.post(
        `${API_URL}/tests/herodraft-configuration/scenario/`,
        { data: { kind } },
      );
      expect(response.status(), await response.text()).toBe(201);
      const scenario: ConfigurationScenario = await response.json();
      scenarios.push(scenario);
      expect(scenario.draft_id).toBeNull();
      return scenario;
    });
    for (const scenario of scenarios) {
      const response = await context.request.delete(
        `${API_URL}/tests/herodraft-configuration/scenario/`,
        { data: { cleanup_token: scenario.cleanup_token } },
      );
      expect(response.status(), await response.text()).toBe(204);
    }
  },
});

export { expect } from '@playwright/test';
