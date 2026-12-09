import type {
  BrowserContext,
  FrameLocator,
  Page,
  WebSocketRoute,
} from '@playwright/test';
import { loginAsUser } from '../../fixtures/auth';
import { BASE_URL } from '../../fixtures/base-url';
import { openActivityHarness } from '../../fixtures/discord-activity';
import {
  createConfigurationDraft,
  expect,
  productPost,
  startConfigurationDraft,
  test,
  type ConfigurationScenario,
  type ConfiguredDraft,
} from '../../fixtures/herodraft-configuration';

type Tamper = 'missing' | 'malformed' | 'unknown' | null;
type Root = Page | FrameLocator;

const DRAFT_SOCKET =
  /\/api\/(herodraft|discord\/activity\/draft)\/\d+\/(\?.*)?$/;
const MUTATIONS = /\/api\/herodraft\/\d+\/(submit-pick|submit-choice)\/$/;
const CONTENT = [
  'herodraft-hero-grid',
  'herodraft-panel',
  'herodraft-chat-toggle',
  'herodraft-chat-preview',
  'herodraft-history-btn',
  'herodraft-confirm-dialog',
];

interface Wire {
  mode: Tamper;
  sockets: WebSocketRoute[];
  sent: string[];
  last: Record<string, unknown> | null;
  mutations: string[];
}

function tamper(
  state: Record<string, unknown>,
  mode: Tamper,
): Record<string, unknown> {
  if (mode === null) return state;
  const copy = structuredClone(state);
  if (mode === 'missing') delete copy.draft_config;
  if (mode === 'malformed') copy.draft_config = { schema_version: '1' };
  if (mode === 'unknown')
    copy.draft_config = {
      ...(copy.draft_config as Record<string, unknown>),
      catalog_key: 'unknown-catalog',
    };
  return copy;
}

async function interceptDraftWire(
  page: Page,
  activityState?: ConfiguredDraft,
): Promise<Wire> {
  const wire: Wire = {
    mode: null,
    sockets: [],
    sent: [],
    last: null,
    mutations: [],
  };
  page.on('request', (request) => {
    if (request.method() === 'POST' && MUTATIONS.test(request.url()))
      wire.mutations.push(request.url());
  });
  await page.routeWebSocket(DRAFT_SOCKET, (ws) => {
    wire.sockets.push(ws);
    if (activityState) {
      ws.onMessage((message) => wire.sent.push(String(message)));
      ws.send(
        JSON.stringify({
          type: 'initial_state',
          draft_state: tamper(
            activityState as unknown as Record<string, unknown>,
            wire.mode,
          ),
        }),
      );
      return;
    }
    const server = ws.connectToServer();
    ws.onMessage((message) => {
      wire.sent.push(String(message));
      server.send(message);
    });
    server.onMessage((message) => {
      const frame = JSON.parse(String(message));
      if (frame.draft_state && typeof frame.draft_state === 'object') {
        wire.last = frame.draft_state;
        frame.draft_state = tamper(frame.draft_state, wire.mode);
      }
      ws.send(JSON.stringify(frame));
    });
  });
  return wire;
}

function suggestionFrames(wire: Wire): string[] {
  return wire.sent.filter((frame) => /suggest|"hero_id"/.test(frame));
}

async function expectNeutral(root: Root, wire: Wire): Promise<void> {
  await expect(root.getByTestId('herodraft-unsupported')).toBeVisible({
    timeout: 20_000,
  });
  for (const id of CONTENT) await expect(root.getByTestId(id)).toHaveCount(0);
  await expect(root.getByTestId('herodraft-modal')).not.toContainText(
    'Anti-Mage',
  );
  await expect(
    root.getByTestId('herodraft-modal').locator('img[src*="dota2/images"]'),
  ).toHaveCount(0);
  await expect(root.locator('[data-sonner-toast]')).toHaveCount(0);
  expect(wire.mutations).toEqual([]);
  expect(suggestionFrames(wire)).toEqual([]);
}

async function openStandalone(page: Page, draftId: number): Promise<void> {
  await page.goto(`${BASE_URL}/herodraft/${draftId}`);
  await expect(page.getByTestId('herodraft-modal')).toBeVisible({
    timeout: 20_000,
  });
}

async function openBracket(
  page: Page,
  scenario: ConfigurationScenario,
): Promise<void> {
  await page.goto(
    `${BASE_URL}/tournament/${scenario.tournament_id}/bracket/match/${scenario.game_id}`,
  );
  await page.getByTestId('view-draft-btn').click();
  await expect(page.getByTestId('herodraft-modal')).toBeVisible({
    timeout: 20_000,
  });
}

async function complete(
  context: BrowserContext,
  draft: ConfiguredDraft,
): Promise<ConfiguredDraft> {
  let state = draft;
  const heroes = draft.draft_config.eligible_hero_ids;
  for (let index = 0; index < state.rounds.length; index++) {
    const active = state.rounds.find((round) => round.state === 'active')!;
    const team = state.draft_teams.find(
      (team) => team.id === active.draft_team,
    )!;
    await loginAsUser(context, team.captain!.pk);
    state = await productPost(context, `/herodraft/${draft.id}/submit-pick/`, {
      hero_id: heroes[index],
    });
  }
  expect(state.state).toBe('completed');
  return state;
}

async function activeCaptain(draft: ConfiguredDraft): Promise<number> {
  const active = draft.rounds.find((round) => round.state === 'active')!;
  return draft.draft_teams.find((team) => team.id === active.draft_team)!
    .captain!.pk;
}

test.describe('@cicd HeroDraft configuration safety gate', () => {
  test('@cicd colliding synthetic Deadlock ID 1 stays neutral in drafting and completed states', async ({
    context,
    page,
    configurationScenario,
    captainConnections,
  }, testInfo) => {
    const scenario = await configurationScenario('deadlock_collision');
    expect(scenario.draft_config?.eligible_hero_ids).toContain(1);
    const created = await createConfigurationDraft(context, scenario);
    await captainConnections(scenario, created);
    const drafting = await startConfigurationDraft(context, scenario, created);
    const wire = await interceptDraftWire(page);
    await loginAsUser(context, scenario.member_ids[0]);
    await openStandalone(page, created.id);
    await expectNeutral(page, wire);
    await page.screenshot({
      path: testInfo.outputPath('deadlock-neutral-standalone.png'),
    });
    await openBracket(page, scenario);
    await expectNeutral(page, wire);
    await page.screenshot({
      path: testInfo.outputPath('deadlock-neutral-bracket.png'),
    });
    await complete(context, drafting);
    await loginAsUser(context, scenario.member_ids[0]);
    await openStandalone(page, created.id);
    await expectNeutral(page, wire);
    await openBracket(page, scenario);
    await expectNeutral(page, wire);
  });

  for (const kind of [
    'missing_config',
    'malformed_config',
    'unknown_config',
  ] as const) {
    test(`@cicd ${kind} wire state is neutral in drafting and completed states`, async ({
      context,
      page,
      configurationScenario,
      captainConnections,
    }) => {
      const scenario = await configurationScenario(kind);
      const created = await createConfigurationDraft(context, scenario);
      await captainConnections(scenario, created);
      const drafting = await startConfigurationDraft(
        context,
        scenario,
        created,
      );
      const wire = await interceptDraftWire(page);
      wire.mode = kind.replace('_config', '') as Tamper;
      await loginAsUser(context, scenario.member_ids[0]);
      await openStandalone(page, created.id);
      await expectNeutral(page, wire);
      await openBracket(page, scenario);
      await expectNeutral(page, wire);
      await complete(context, drafting);
      await loginAsUser(context, scenario.member_ids[0]);
      await openStandalone(page, created.id);
      await expectNeutral(page, wire);
      await openBracket(page, scenario);
      await expectNeutral(page, wire);
    });
  }

  for (const kind of [
    'deadlock_collision',
    'missing_config',
    'malformed_config',
    'unknown_config',
  ] as const) {
    test(`@cicd Activity keeps dedicated ${kind} drafting and completed states neutral`, async ({
      context,
      page,
      configurationScenario,
      captainConnections,
    }, testInfo) => {
      const scenario = await configurationScenario(kind);
      const created = await createConfigurationDraft(context, scenario);
      await captainConnections(scenario, created);
      const drafting = await startConfigurationDraft(
        context,
        scenario,
        created,
      );
      const login = await loginAsUser(context, scenario.captain_ids[0]);
      const wire = await interceptDraftWire(page, drafting);
      wire.mode =
        kind === 'deadlock_collision'
          ? null
          : (kind.replace('_config', '') as Tamper);
      await page.route('**/api/discord/activity/session/', (route) =>
        route.fulfill({
          json: {
            access_token: 'synthetic-activity-access',
            token: 'synthetic-activity-token',
            draft_id: created.id,
            kind: 'hero',
            tournament_id: scenario.tournament_id,
            scope: 'tournament',
            initial_view: { kind: 'hero', id: created.id },
            user: login.user,
            site_url: BASE_URL,
          },
        }),
      );
      await page.route('**/api/discord/activity/drafts/', (route) =>
        route.fulfill({
          json: {
            tournament: {
              id: scenario.tournament_id,
              name: 'Configuration fixture',
            },
            team_draft: null,
            hero_drafts: [],
            launch_intent: null,
            notice: null,
            site_url: BASE_URL,
          },
        }),
      );
      const activity = await openActivityHarness(page, {
        instance_id: 'configuration-fixture',
        guild_id: '900000000000000001',
        channel_id: '900000000000000002',
        code: 'synthetic-code',
        discord_id: '900000000000000003',
        user_id: scenario.captain_ids[0],
        tournament_id: scenario.tournament_id,
        herodraft_id: created.id,
      });
      await expect(activity.getByTestId('activity-header')).toBeVisible({
        timeout: 30_000,
      });
      await expectNeutral(activity, wire);
      await page.screenshot({
        path: testInfo.outputPath('activity-neutral.png'),
      });
      const completed = await complete(context, drafting);
      wire.sockets.at(-1)!.send(
        JSON.stringify({
          type: 'initial_state',
          draft_state: tamper(
            completed as unknown as Record<string, unknown>,
            wire.mode,
          ),
        }),
      );
      await expectNeutral(activity, wire);
    });
  }

  test('@cicd supported to unsupported to supported recovers without reload or stale dispatch', async ({
    context,
    page,
    configurationScenario,
    captainConnections,
  }, testInfo) => {
    const scenario = await configurationScenario('supported');
    const created = await createConfigurationDraft(context, scenario);
    await captainConnections(scenario, created);
    const drafting = await startConfigurationDraft(context, scenario, created);
    const heroId = drafting.draft_config.eligible_hero_ids[0];
    const wire = await interceptDraftWire(page);
    await loginAsUser(context, await activeCaptain(drafting));
    await openStandalone(page, created.id);
    await expect(page.getByTestId('herodraft-hero-grid')).toBeVisible({
      timeout: 20_000,
    });
    await page.screenshot({ path: testInfo.outputPath('dota-supported.png') });
    await page.getByTestId(`herodraft-hero-${heroId}`).click();
    await expect(page.getByTestId('herodraft-confirm-dialog')).toBeVisible();
    const staleConfirm = await page
      .getByTestId('herodraft-confirm-submit')
      .elementHandle();
    const navigations: string[] = [];
    page.on('framenavigated', (frame) => {
      if (frame === page.mainFrame()) navigations.push(frame.url());
    });

    wire.mode = 'malformed';
    const socket = wire.sockets.at(-1)!;
    socket.send(
      JSON.stringify({
        type: 'herodraft_event',
        event_type: 'draft_state',
        draft_state: tamper(wire.last!, 'malformed'),
      }),
    );
    await expectNeutral(page, wire);
    await page.screenshot({
      path: testInfo.outputPath('dota-unsupported.png'),
    });

    wire.mode = null;
    await page.getByTestId('herodraft-unsupported-reconnect').click();
    await expect(page.getByTestId('herodraft-hero-grid')).toBeVisible({
      timeout: 20_000,
    });
    await expect(page.getByTestId('herodraft-confirm-dialog')).toHaveCount(0);
    await staleConfirm!.evaluate((button: HTMLButtonElement) => button.click());
    expect(wire.mutations).toEqual([]);
    expect(suggestionFrames(wire)).toEqual([]);
    await expect(page.getByTestId('herodraft-chat-preview')).toHaveCount(0);
    await expect(page.locator('[data-sonner-toast]')).not.toContainText([
      'Anti-Mage',
    ]);
    expect(navigations).toEqual([]);
    await page.screenshot({ path: testInfo.outputPath('dota-recovered.png') });

    // Reconnecting a captain socket is a real disconnect, which pauses the draft.
    const paused = page.getByTestId('herodraft-paused-overlay');
    await expect(paused).toBeVisible();
    await page.getByTestId('herodraft-resume-btn').click();
    await expect(paused).toHaveCount(0, { timeout: 15_000 });
    await page.getByTestId(`herodraft-hero-${heroId}`).click();
    const pick = page.waitForResponse((response) =>
      MUTATIONS.test(response.url()),
    );
    await page.getByTestId('herodraft-confirm-submit').click();
    expect((await pick).status()).toBe(200);
    expect(wire.mutations).toHaveLength(1);
  });
});
