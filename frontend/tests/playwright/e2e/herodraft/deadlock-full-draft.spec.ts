import type { Browser, BrowserContext, Locator, Page } from '@playwright/test';
import { loginAsUser, loginUser } from '../../fixtures/auth';
import { API_URL, BASE_URL } from '../../fixtures/base-url';
import {
  createConfigurationDraft,
  expect,
  test,
  type ConfigurationScenario,
  type ConfiguredDraft,
} from '../../fixtures/herodraft-configuration';
import { HeroDraftPage } from '../../helpers/HeroDraftPage';

/**
 * Deadlock six-a-side hero draft on the verified deadlock-18 preset, driven
 * through the shared draft UI with the text-only Deadlock presentation.
 */

const DESKTOP = { width: 1440, height: 900 };
const ACTIONS = 18;

interface Actor {
  context: BrowserContext;
  page: Page;
  draftPage: HeroDraftPage;
  frames: string[];
  login: (context: BrowserContext) => Promise<unknown>;
}

async function newActor(
  browser: Browser,
  login: (context: BrowserContext) => Promise<unknown>,
): Promise<Actor> {
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    viewport: DESKTOP,
  });
  await login(context);
  const actor: Actor = {
    context,
    page: await context.newPage(),
    draftPage: undefined as unknown as HeroDraftPage,
    frames: [],
    login,
  };
  watch(actor);
  return actor;
}

function watch(actor: Actor): void {
  actor.draftPage = new HeroDraftPage(actor.page);
  actor.page.on('websocket', (ws) => {
    ws.on('framereceived', (frame) => actor.frames.push(String(frame.payload)));
  });
}

async function openDraft(actor: Actor, draftId: number): Promise<void> {
  await actor.page.goto(`${BASE_URL}/herodraft/${draftId}`);
  await actor.draftPage.waitForModal();
  await actor.draftPage.waitForConnection(20_000);
}

async function fetchDraft(
  probe: BrowserContext,
  draftId: number,
): Promise<ConfiguredDraft> {
  const response = await probe.request.get(`${API_URL}/herodraft/${draftId}/`);
  expect(response.ok(), await response.text()).toBe(true);
  return response.json();
}

function activeRound(draft: ConfiguredDraft) {
  const round = draft.rounds.find((r) => r.state === 'active');
  if (!round) throw new Error(`no active round in state ${draft.state}`);
  return round;
}

function activeCaptain(draft: ConfiguredDraft): number {
  const round = activeRound(draft);
  return draft.draft_teams.find((t) => t.id === round.draft_team)!.captain!.pk;
}

function heroVisualImages(page: Page): Locator {
  return page.locator('[data-testid="hero-visual"] img');
}

async function expectNoHeroArt(page: Page): Promise<void> {
  await expect(
    page.locator(
      '[data-testid="herodraft-modal"] [data-testid="hero-visual"] img',
    ),
  ).toHaveCount(0);
  await expect(heroVisualImages(page)).toHaveCount(0);
  await expect(
    page.locator('img[src*="placeholder-hero"], img[src*="steamstatic"]'),
  ).toHaveCount(0);
}

function expectNoFrameContains(actor: Actor, needle: string): void {
  const hits = actor.frames.filter((f) => f.includes(needle));
  expect(hits, `frames containing ${needle}`).toEqual([]);
}

function rosterButtons(page: Page, side: 'a' | 'b'): Locator {
  return page.locator(
    `[data-testid="herodraft-team-${side}"] [data-testid^="herodraft-team-${side}-"][data-testid$="-button"]`,
  );
}

async function suggestPick(actor: Actor, heroId: number): Promise<void> {
  const hero = actor.page.getByTestId(`herodraft-hero-${heroId}`);
  await hero.scrollIntoViewIfNeeded();
  const box = await hero.boundingBox();
  if (!box) throw new Error(`hero ${heroId} has no bounding box`);
  await actor.page.mouse.click(box.x + box.width / 2, box.y + box.height / 2, {
    button: 'right',
  });
  const menu = actor.page.getByTestId('herodraft-hero-suggest-menu');
  await expect(menu).toBeVisible();
  await expect(menu.locator('[data-testid="hero-visual"] img')).toHaveCount(0);
  await actor.page.getByTestId('herodraft-hero-suggest-pick').click();
  await expect(menu).toBeHidden();
}

async function openChatPanel(page: Page): Promise<void> {
  const panel = page.getByTestId('herodraft-chat-panel');
  if (await panel.isVisible()) return;
  await page.getByTestId('herodraft-chat-toggle').click();
  await expect(panel).toBeVisible();
}

async function sendTeamChat(page: Page, text: string): Promise<void> {
  await openChatPanel(page);
  const input = page.getByTestId('herodraft-chat-input');
  await expect(input).toBeEnabled({ timeout: 15_000 });
  await input.fill(text);
  await input.press('Enter');
  await expect(input).toHaveValue('');
}

async function chooseSide(
  actor: Actor,
  prefix: 'choice' | 'remaining',
  choice: 'first-pick' | 'radiant',
): Promise<void> {
  await expect(
    actor.page.getByTestId(`herodraft-${prefix}-radiant`),
  ).toHaveText('Side A');
  await expect(actor.page.getByTestId(`herodraft-${prefix}-dire`)).toHaveText(
    'Side B',
  );
  await actor.page.getByTestId(`herodraft-${prefix}-${choice}`).click();
  const dialog = actor.page.getByTestId('herodraft-confirm-choice-dialog');
  await expect(dialog).toBeVisible();
  await actor.page.getByTestId('herodraft-confirm-choice-submit').click();
  await expect(dialog).toBeHidden({ timeout: 10_000 });
}

async function submitHero(captain: Actor, heroId: number): Promise<void> {
  const page = captain.page;
  const tile = page
    .getByTestId(`herodraft-hero-${heroId}`)
    .getByTestId('hero-initials');
  await expect(tile).toBeVisible();
  await tile.scrollIntoViewIfNeeded();
  await tile.click();
  const dialog = page.getByTestId('herodraft-confirm-dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByTestId('hero-initials')).toBeVisible();
  await expect(dialog.locator('[data-testid="hero-visual"] img')).toHaveCount(
    0,
  );
  const pick = page.waitForResponse((r) =>
    /\/api\/herodraft\/\d+\/submit-pick\/$/.test(r.url()),
  );
  await page.getByTestId('herodraft-confirm-submit').click();
  expect((await pick).status()).toBe(200);
  await expect(dialog).toBeHidden();
}

test.describe('@cicd Deadlock six-a-side hero draft', () => {
  const opened: BrowserContext[] = [];

  test.afterEach(async () => {
    for (const context of opened.splice(0)) {
      await context.close().catch(() => {});
    }
  });

  test('@cicd drafts all 18 actions with Deadlock labels, rosters, privacy and no hero art', async ({
    browser,
    actor,
    configurationScenario,
  }, testInfo) => {
    test.setTimeout(300_000);
    const scenario: ConfigurationScenario =
      await configurationScenario('deadlock_supported');
    expect(scenario.draft_config?.sequence_source).toMatchObject({
      kind: 'preset',
      key: 'deadlock-18',
    });
    expect(scenario.draft_config?.team_size).toBe(6);
    const created = await createConfigurationDraft(actor, scenario);
    const heroes = created.draft_config.eligible_hero_ids;
    expect(heroes.length).toBeGreaterThan(ACTIONS);
    const probe = await browser.newContext({ ignoreHTTPSErrors: true });
    opened.push(probe);

    const [captainAPk, captainBPk] = scenario.captain_ids;
    const captainA = await newActor(browser, (c) => loginAsUser(c, captainAPk));
    const captainB = await newActor(browser, (c) => loginAsUser(c, captainBPk));
    const member = await newActor(browser, (c) =>
      loginAsUser(c, scenario.member_ids[0]),
    );
    const spectator = await newActor(browser, loginUser);
    opened.push(
      ...[captainA, captainB, member, spectator].map((a) => a.context),
    );
    const byPk = new Map([
      [captainAPk, captainA],
      [captainBPk, captainB],
    ]);

    await openDraft(captainA, created.id);
    await openDraft(captainB, created.id);
    await captainA.draftPage.clickReady();
    await captainB.draftPage.clickReady();
    await captainA.draftPage.flipCoinButton.waitFor({ timeout: 15_000 });
    await captainA.draftPage.clickFlipCoin();
    await expect
      .poll(async () => (await fetchDraft(probe, created.id)).state, {
        timeout: 15_000,
      })
      .toBe('choosing');
    const rolled = await fetchDraft(probe, created.id);
    const winner = byPk.get(rolled.roll_winner!.captain!.pk)!;
    const loser = winner === captainA ? captainB : captainA;
    await expect(
      winner.page.getByTestId('herodraft-winner-choices'),
    ).toBeVisible({ timeout: 15_000 });
    await chooseSide(winner, 'choice', 'first-pick');
    await expect(loser.page.getByTestId('herodraft-loser-choices')).toBeVisible(
      {
        timeout: 15_000,
      },
    );
    await chooseSide(loser, 'remaining', 'radiant');
    await captainA.draftPage.waitForPhaseTransition('drafting', 15_000);
    await captainB.draftPage.waitForPhaseTransition('drafting', 15_000);

    await openDraft(member, created.id);
    await openDraft(spectator, created.id);

    for (const viewer of [captainA, captainB, spectator]) {
      await expect(rosterButtons(viewer.page, 'a')).toHaveCount(6);
      await expect(rosterButtons(viewer.page, 'b')).toHaveCount(6);
      await expect(
        viewer.page.locator(
          '[data-testid="herodraft-hero-grid"] [data-testid="hero-initials"]',
        ),
      ).toHaveCount(heroes.length);
      await expectNoHeroArt(viewer.page);
    }
    await captainA.page.getByTestId('herodraft-topbar').screenshot({
      path: testInfo.outputPath('deadlock-topbar.png'),
    });
    for (const width of [1280, 1024]) {
      await captainA.page.setViewportSize({ width, height: 720 });
      await captainA.page.getByTestId('herodraft-topbar').screenshot({
        path: testInfo.outputPath(`deadlock-topbar-${width}.png`),
      });
    }
    await captainA.page.setViewportSize(DESKTOP);

    const suggested = heroes[ACTIONS];
    const sentinel = `deadlock-team-${testInfo.testId}-${Date.now()}`;

    for (let index = 0; index < ACTIONS; index++) {
      const state = await fetchDraft(probe, created.id);
      expect(state.state).toBe('drafting');
      const round = activeRound(state);
      expect(round.round_number).toBe(index + 1);
      const captain = byPk.get(activeCaptain(state))!;
      const other = captain === captainA ? captainB : captainA;

      if (index === 6) {
        await captainA.page.screenshot({
          path: testInfo.outputPath('deadlock-mid-draft-grid.png'),
        });

        await suggestPick(member, suggested);
        const suggestion = captainA.page.locator(
          `[data-testid^="herodraft-chat-message-"][data-kind="suggest_pick"][data-hero-id="${suggested}"]`,
        );
        await openChatPanel(captainA.page);
        await expect(suggestion).toHaveCount(1, { timeout: 15_000 });
        await expect(suggestion.getByTestId('hero-visual')).not.toHaveCount(0);
        await expect(
          suggestion.locator('[data-testid="hero-visual"] img'),
        ).toHaveCount(0);

        await sendTeamChat(member.page, sentinel);
        await expect(
          captainA.page
            .locator('[data-testid^="herodraft-chat-message-"]')
            .filter({ hasText: sentinel }),
        ).toHaveCount(1, { timeout: 15_000 });

        // Team-scoped frames have reached the teammate; outsiders get none.
        for (const outsider of [captainB, spectator]) {
          await expect(
            outsider.page.locator(
              '[data-testid^="herodraft-chat-message-"][data-kind^="suggest_"]',
            ),
          ).toHaveCount(0);
          await expect(
            outsider.page.getByTestId(
              `herodraft-hero-${suggested}-pick-suggesters`,
            ),
          ).toHaveCount(0);
          expectNoFrameContains(outsider, sentinel);
          expectNoFrameContains(outsider, 'suggest_');
        }
      }

      if (index === 9) {
        await captain.page.close();
        await expect
          .poll(
            async () => {
              const draft = await fetchDraft(probe, created.id);
              return draft.state;
            },
            { timeout: 15_000 },
          )
          .toBe('paused');
        captain.page = await captain.context.newPage();
        watch(captain);
        await openDraft(captain, created.id);
        await expect(captain.draftPage.pausedOverlay).toBeVisible();
        await captain.page.getByTestId('herodraft-resume-btn').click();
        await expect(captain.draftPage.pausedOverlay).toHaveCount(0, {
          timeout: 20_000,
        });
        await expect(
          captain.page.getByTestId(`herodraft-round-${round.round_number}`),
        ).toHaveAttribute('data-round-active', 'true');
        const resumed = await fetchDraft(probe, created.id);
        expect(resumed.state).toBe('drafting');
        expect(activeRound(resumed).round_number).toBe(round.round_number);
      }

      await submitHero(captain, heroes[index]);
      const toastVisuals = other.page.locator(
        '[data-sonner-toast] [data-testid="hero-visual"]',
      );
      await expect(toastVisuals.first()).toBeVisible({ timeout: 10_000 });
      await expect(toastVisuals.locator('img')).toHaveCount(0);
      if (index < ACTIONS - 1)
        await expect(
          spectator.page.getByTestId(`herodraft-round-${index + 1}-hero`),
        ).toHaveAttribute('data-hero-id', String(heroes[index]));
    }

    await expect
      .poll(async () => (await fetchDraft(probe, created.id)).state)
      .toBe('completed');

    for (const viewer of [captainA, captainB, spectator]) {
      const view = viewer.page.getByTestId('completed-draft-view');
      await expect(view).toBeVisible({ timeout: 15_000 });
      for (const side of ['radiant', 'dire'] as const) {
        const panel = viewer.page.getByTestId(`completed-draft-${side}`);
        await expect(panel).toContainText(
          side === 'radiant' ? 'Side A' : 'Side B',
        );
        await expect(
          panel.locator(`[data-testid^="completed-draft-${side}-pick-"]`),
        ).toHaveCount(6);
        await expect(panel.getByTestId('hero-initials')).toHaveCount(6);
      }
      await expectNoHeroArt(viewer.page);
    }
    await spectator.page.getByTestId('completed-draft-view').screenshot({
      path: testInfo.outputPath('deadlock-completed.png'),
    });

    await spectator.page.getByTestId('completed-draft-view-full').click();
    for (let index = 0; index < ACTIONS; index++)
      await expect(
        spectator.page.getByTestId(`herodraft-round-${index + 1}-hero`),
      ).toHaveAttribute('data-hero-id', String(heroes[index]));
    await expectNoHeroArt(spectator.page);

    await spectator.page.getByTestId('herodraft-history-btn').click();
    const history = spectator.page.getByRole('dialog', {
      name: 'Draft History',
    });
    await expect(history).toBeVisible();
    await expect(history.getByText(/^(Ban|Pick) \d+: /)).toHaveCount(ACTIONS);
    await expect(history).not.toContainText('Unknown Hero');
    await expect(history.getByTestId('hero-initials')).toHaveCount(ACTIONS);
    await expectNoHeroArt(spectator.page);
    expectNoFrameContains(spectator, sentinel);
    expectNoFrameContains(spectator, 'suggest_');
  });
});
