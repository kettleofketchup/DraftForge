import {
  expect,
  test,
  type Browser,
  type BrowserContext,
  type Locator,
  type Page,
} from '@playwright/test';
import { loginAsUser, loginUser } from '../../fixtures/auth';
import { API_URL, BASE_URL } from '../../fixtures/base-url';
import { postWithCsrf } from '../../fixtures/events';
import { HeroDraftPage } from '../../helpers/HeroDraftPage';

/**
 * HeroDraft chat: per-team privacy, /all chat, and right-click suggestions.
 *
 * Uses the shared Real Tournament 38 draft via the drafting_phase key, which
 * resets the draft (and its chat) on every fetch.
 */

interface DraftTeamInfo {
  id: number;
  captain: { pk: number; username: string; discordId: string };
  team_name: string;
  is_first_pick: boolean | null;
  member_pks: number[];
}

interface DraftInfo {
  pk: number;
  draft_teams: DraftTeamInfo[];
}

interface Actor {
  context: BrowserContext;
  page: Page;
  draftPage: HeroDraftPage;
  frames: string[];
}

interface ChatFrame {
  type: string;
  viewer?: { role: string; team_id: number | null };
  messages?: Array<{ body: string; kind: string; hero_id: number | null }>;
  message?: { body: string; kind: string; hero_id: number | null };
}

const AVAILABLE_HERO = 1;
const AVAILABLE_HERO_NAME = 'Anti-Mage';
const AVAILABLE_HERO_ICON =
  'https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/heroes/icons/antimage.png?';
const DESKTOP = { width: 1440, height: 900 };
const BANNED_HERO = 2;

async function fetchDraft(context: BrowserContext): Promise<DraftInfo> {
  const res = await context.request.get(
    `${API_URL}/tests/herodraft-by-key/drafting_phase/`,
    { failOnStatusCode: false, timeout: 15000 },
  );
  if (!res.ok()) {
    throw new Error(
      `herodraft-by-key/drafting_phase failed: ${res.status()} ${await res.text()}`,
    );
  }
  return res.json();
}

async function newActor(
  browser: Browser,
  login: (context: BrowserContext) => Promise<unknown>,
  viewport = { width: 1280, height: 720 },
): Promise<Actor> {
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    viewport,
  });
  await login(context);
  const page = await context.newPage();
  const frames: string[] = [];
  page.on('websocket', (ws) => {
    ws.on('framereceived', (frame) => {
      frames.push(String(frame.payload));
    });
  });
  return { context, page, draftPage: new HeroDraftPage(page), frames };
}

async function openDraft(actor: Actor, draftPk: number): Promise<void> {
  await actor.page.goto(`${BASE_URL}/herodraft/${draftPk}`);
  await actor.draftPage.waitForModal();
  await actor.draftPage.waitForConnection(20000);
  await expect
    .poll(() => chatHistories(actor).length, { timeout: 15000 })
    .toBeGreaterThan(0);
}

function parsedFrames(actor: Actor): ChatFrame[] {
  const out: ChatFrame[] = [];
  for (const raw of actor.frames) {
    try {
      out.push(JSON.parse(raw));
    } catch {
      // non-JSON frames are irrelevant here
    }
  }
  return out;
}

function chatHistories(actor: Actor): ChatFrame[] {
  return parsedFrames(actor).filter((f) => f.type === 'chat_history');
}

function lastViewerRole(actor: Actor): string | undefined {
  return chatHistories(actor).at(-1)?.viewer?.role;
}

function expectNoFrameContains(actor: Actor, needle: string): void {
  const hits = actor.frames.filter((f) => f.includes(needle));
  expect(hits, `frames containing ${needle}`).toEqual([]);
}

function expectNoSuggestionFrames(actor: Actor): void {
  for (const frame of parsedFrames(actor)) {
    const messages = [
      ...(frame.messages ?? []),
      ...(frame.message ? [frame.message] : []),
    ];
    for (const m of messages) {
      expect(m.kind, `suggestion leaked in ${frame.type}`).toBe('text');
      expect(m.hero_id).toBeNull();
    }
  }
}

function chatInput(page: Page): Locator {
  return page.getByTestId('herodraft-chat-input');
}

function chatRows(page: Page): Locator {
  return page.locator('[data-testid^="herodraft-chat-message-"]');
}

function chatRow(page: Page, text: string): Locator {
  return chatRows(page).filter({ hasText: text });
}

async function openChatPanel(page: Page): Promise<void> {
  const panel = page.getByTestId('herodraft-chat-panel');
  if (await panel.isVisible()) return;
  await page.getByTestId('herodraft-chat-toggle').click();
  await expect(panel).toBeVisible();
}

async function sendChat(page: Page, text: string): Promise<void> {
  const input = chatInput(page);
  await expect(input).toBeEnabled({ timeout: 15000 });
  await input.fill(text);
  await expect(page.getByTestId('herodraft-chat-send')).toBeEnabled();
  await input.press('Enter');
  await expect(input).toHaveValue('');
}

async function rightClickHero(page: Page, heroId: number): Promise<void> {
  const hero = page.getByTestId(`herodraft-hero-${heroId}`);
  await hero.scrollIntoViewIfNeeded();
  const box = await hero.boundingBox();
  if (!box) throw new Error(`hero ${heroId} has no bounding box`);
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2, {
    button: 'right',
  });
}

/**
 * Waits for the server to process the captains' disconnects; a late one
 * landing after the next test's reset would pause the fresh draft.
 */
async function waitForCaptainsDisconnected(
  browser: Browser,
  draftPk: number,
): Promise<void> {
  const probe = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    await expect
      .poll(
        async () => {
          const res = await probe.request.get(
            `${API_URL}/herodraft/${draftPk}/`,
          );
          const body: { draft_teams: Array<{ is_connected: boolean }> } =
            await res.json();
          return body.draft_teams.some((t) => t.is_connected);
        },
        { timeout: 15000 },
      )
      .toBe(false);
  } finally {
    await probe.close();
  }
}

function sentinelFor(label: string): string {
  return `chat-${label}-${test.info().testId}-${Date.now()}`;
}

/** Sends an all-chat line and waits until every listed actor has it. */
async function allChatBarrier(
  sender: Actor,
  receivers: Actor[],
): Promise<void> {
  const barrier = sentinelFor('barrier');
  await sendChat(sender.page, `/all ${barrier}`);
  for (const r of receivers) {
    await expect
      .poll(() => r.frames.some((f) => f.includes(barrier)), {
        timeout: 15000,
      })
      .toBe(true);
  }
}

async function suggestHero(
  actor: Actor,
  heroId: number,
  action: 'pick' | 'ban',
): Promise<void> {
  await rightClickHero(actor.page, heroId);
  const menu = actor.page.getByTestId('herodraft-hero-suggest-menu');
  await expect(menu).toBeVisible();
  await actor.page.getByTestId(`herodraft-hero-suggest-${action}`).click();
  await expect(menu).toBeHidden();
}

function suggestionChip(
  page: Page,
  heroId: number,
  action: 'pick' | 'ban',
): Locator {
  return page.locator(
    `[data-testid^="herodraft-chat-message-"][data-kind="suggest_${action}"][data-hero-id="${heroId}"] [data-testid^="herodraft-chat-suggestion-"]`,
  );
}

const TINT_CLASS = /(^|\s)bg-(ban|pick)-surface\/80(\s|$)/;

function tintClass(action: 'pick' | 'ban'): RegExp {
  return new RegExp(`(^|\\s)bg-${action}-surface/80(\\s|$)`);
}

async function submitPickViaApi(
  captain: Actor,
  draftPk: number,
  heroId: number,
): Promise<void> {
  const res = await postWithCsrf(
    captain.context,
    `${API_URL}/herodraft/${draftPk}/submit-pick/`,
    { hero_id: heroId },
  );
  expect(res.ok(), `submit-pick ${heroId}: ${await res.text()}`).toBe(true);
}

test.describe('@cicd HeroDraft chat', () => {
  let draft: DraftInfo;
  let teamA: DraftTeamInfo;
  let teamB: DraftTeamInfo;
  let memberAPk: number;
  let captainA: Actor;
  let memberA: Actor;
  let captainB: Actor;
  let spectator: Actor;
  const extraContexts: BrowserContext[] = [];

  async function setUp(
    browser: Browser,
    memberViewport?: { width: number; height: number },
  ): Promise<void> {
    const setupContext = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      draft = await fetchDraft(setupContext);
    } finally {
      await setupContext.close();
    }
    [teamA, teamB] = draft.draft_teams;
    const teamBUsers = new Set([teamB.captain.pk, ...teamB.member_pks]);
    const candidate = teamA.member_pks.find(
      (pk) => pk !== teamA.captain.pk && !teamBUsers.has(pk),
    );
    if (candidate === undefined) {
      throw new Error(`${teamA.team_name} has no non-captain member`);
    }
    memberAPk = candidate;

    captainA = await newActor(browser, (c) => loginAsUser(c, teamA.captain.pk));
    captainB = await newActor(browser, (c) => loginAsUser(c, teamB.captain.pk));
    memberA = await newActor(
      browser,
      (c) => loginAsUser(c, memberAPk),
      memberViewport,
    );
    spectator = await newActor(browser, loginUser);

    // Captains first: a drafting draft pauses if a connected captain has no
    // heartbeat once the tick loop starts.
    await openDraft(captainA, draft.pk);
    await openDraft(captainB, draft.pk);
    await openDraft(memberA, draft.pk);
    await openDraft(spectator, draft.pk);

    expect(lastViewerRole(captainA)).toBe('member');
    expect(lastViewerRole(memberA)).toBe('member');
    expect(lastViewerRole(captainB)).toBe('member');
    expect(lastViewerRole(spectator)).toBe('spectator');
  }

  test.afterEach(async ({ browser }) => {
    for (const actor of [captainA, memberA, captainB, spectator]) {
      await actor?.context.close().catch(() => {});
    }
    for (const context of extraContexts.splice(0)) {
      await context.close().catch(() => {});
    }
    if (draft) await waitForCaptainsDisconnected(browser, draft.pk);
  });

  test('team message reaches only the sender team', async ({ browser }) => {
    test.setTimeout(120000);
    await setUp(browser);
    const sentinel = sentinelFor('team');

    await openChatPanel(captainA.page);
    await sendChat(captainA.page, sentinel);

    await openChatPanel(memberA.page);
    await expect(chatRow(memberA.page, sentinel)).toHaveAttribute(
      'data-channel',
      'team',
    );
    await expect(chatRow(captainA.page, sentinel)).toBeVisible();

    await allChatBarrier(captainA, [captainB, spectator]);
    await openChatPanel(captainB.page);
    await openChatPanel(spectator.page);
    await expect(chatRow(captainB.page, sentinel)).toHaveCount(0);
    await expect(chatRow(spectator.page, sentinel)).toHaveCount(0);
    expectNoFrameContains(captainB, sentinel);
    expectNoFrameContains(spectator, sentinel);
  });

  test('/all message reaches everyone', async ({ browser }) => {
    test.setTimeout(120000);
    await setUp(browser);
    const sentinel = sentinelFor('all');

    await openChatPanel(memberA.page);
    await sendChat(memberA.page, `/all glhf ${sentinel}`);

    for (const actor of [captainA, memberA, captainB, spectator]) {
      await openChatPanel(actor.page);
      await expect(chatRow(actor.page, sentinel)).toHaveAttribute(
        'data-channel',
        'all',
      );
    }
  });

  test('Enter opens chat and Escape closes it', async ({ browser }) => {
    test.setTimeout(120000);
    await setUp(browser, DESKTOP);
    const page = memberA.page;
    const panel = page.getByTestId('herodraft-chat-panel');
    const input = chatInput(page);

    await expect(input).toBeEnabled({ timeout: 15000 });
    await expect(page.getByTestId('herodraft-chat-enter-hint')).toBeVisible();
    await expect(panel).toBeHidden();

    await page.keyboard.press('Enter');
    await expect(panel).toBeVisible();
    await expect(input).toBeFocused();
    await expect(page.getByTestId('herodraft-chat-enter-hint')).toBeHidden();

    await page.keyboard.press('Escape');
    await expect(panel).toBeHidden();
    await expect(input).not.toBeFocused();

    await page.keyboard.press('Enter');
    await expect(input).toBeFocused();
    const sentinel = sentinelFor('enter');
    await page.keyboard.type(sentinel);
    await page.keyboard.press('Enter');
    await expect(input).toHaveValue('');
    await expect(chatRow(page, sentinel)).toBeVisible();
  });

  test('spectator composer is read-only', async ({ browser }) => {
    test.setTimeout(120000);
    await setUp(browser);

    await expect(chatInput(spectator.page)).toBeDisabled();
    await expect(chatInput(spectator.page)).toHaveAttribute(
      'placeholder',
      /spectators/i,
    );
    await expect(
      spectator.page.getByTestId('herodraft-chat-send'),
    ).toBeDisabled();
    await expect(
      spectator.page
        .getByTestId('herodraft-bottom-toolbar')
        .getByText('Under Construction'),
    ).toHaveCount(0);
  });

  test('right-click suggestion stays on the team', async ({ browser }) => {
    test.setTimeout(120000);
    await setUp(browser, DESKTOP);

    await rightClickHero(memberA.page, AVAILABLE_HERO);
    const menu = memberA.page.getByTestId('herodraft-hero-suggest-menu');
    await expect(menu).toBeVisible();
    await memberA.page.getByTestId('herodraft-hero-suggest-ban').click();
    await expect(menu).toBeHidden();
    const preview = memberA.page.getByTestId('herodraft-chat-preview-line');
    await expect(preview).toContainText(AVAILABLE_HERO_NAME);
    await expect(preview).toContainText('BAN');

    await openChatPanel(captainA.page);
    const suggestion = captainA.page.locator(
      `[data-testid^="herodraft-chat-message-"][data-kind="suggest_ban"][data-hero-id="${AVAILABLE_HERO}"]`,
    );
    await expect(suggestion).toHaveCount(1);
    await expect(
      suggestion.locator('[data-testid^="herodraft-chat-suggestion-"]'),
    ).toContainText('BAN');
    await expect(suggestion).toContainText(AVAILABLE_HERO_NAME);
    await expect(
      suggestionChip(captainA.page, AVAILABLE_HERO, 'ban').locator('img'),
    ).toHaveAttribute('src', AVAILABLE_HERO_ICON);
    await expect(
      suggesters(captainA.page, AVAILABLE_HERO, 'ban'),
    ).toHaveAttribute('data-count', '1');

    await rightClickHero(memberA.page, AVAILABLE_HERO);
    await memberA.page.getByTestId('herodraft-hero-unsuggest-ban').click();
    await expect(menu).toBeHidden();
    const withdrawal = captainA.page.locator(
      `[data-testid^="herodraft-chat-message-"][data-kind="unsuggest_ban"][data-hero-id="${AVAILABLE_HERO}"]`,
    );
    await expect(withdrawal).toContainText('removed');
    await expect(withdrawal).toContainText('BAN');
    await expect(withdrawal.locator('.line-through')).toHaveText(
      AVAILABLE_HERO_NAME,
    );
    for (const actor of [captainA, memberA]) {
      await expect(suggesters(actor.page, AVAILABLE_HERO, 'ban')).toHaveCount(
        0,
      );
    }
    await expect(preview.filter({ hasText: 'removed' })).toHaveCount(0);
    await expect(preview).toHaveCount(0, { timeout: 10000 });

    await allChatBarrier(memberA, [captainB, spectator]);
    for (const outsider of [captainB, spectator]) {
      await openChatPanel(outsider.page);
      await expect(
        outsider.page.locator(
          '[data-testid^="herodraft-chat-message-"][data-kind^="suggest_"]',
        ),
      ).toHaveCount(0);
      expectNoSuggestionFrames(outsider);
      expectNoFrameContains(outsider, 'suggest_');
      expectNoFrameContains(outsider, 'unsuggest_');
    }
  });

  test('spectator right-click keeps the browser menu', async ({ browser }) => {
    test.setTimeout(120000);
    await setUp(browser);

    await spectator.page.evaluate(() => {
      const w = window as Window & { __heroContextPrevented?: boolean[] };
      w.__heroContextPrevented = [];
      window.addEventListener('contextmenu', (e) => {
        w.__heroContextPrevented?.push(e.defaultPrevented);
      });
    });
    await rightClickHero(spectator.page, AVAILABLE_HERO);
    await expect(
      spectator.page.getByTestId('herodraft-hero-suggest-menu'),
    ).toHaveCount(0);
    const prevented = await spectator.page.evaluate(
      () =>
        (window as Window & { __heroContextPrevented?: boolean[] })
          .__heroContextPrevented,
    );
    expect(prevented).toEqual([false]);
  });

  test('suggest menu is disabled on a banned hero', async ({ browser }) => {
    test.setTimeout(120000);
    await setUp(browser);

    const firstPick = teamA.is_first_pick ? captainA : captainB;
    await firstPick.draftPage.clickHero(BANNED_HERO);
    await firstPick.draftPage.confirmHeroSelection();
    await memberA.draftPage.assertHeroUnavailable(BANNED_HERO);

    await rightClickHero(memberA.page, BANNED_HERO);
    await expect(
      memberA.page.getByTestId('herodraft-hero-suggest-menu'),
    ).toBeVisible();
    for (const id of [
      'herodraft-hero-suggest-pick',
      'herodraft-hero-suggest-ban',
    ]) {
      await expect(memberA.page.getByTestId(id)).toHaveAttribute(
        'data-disabled',
        '',
      );
    }
  });

  test('reload restores team and all history', async ({ browser }) => {
    test.setTimeout(120000);
    await setUp(browser);
    const teamSentinel = sentinelFor('team');
    const allSentinel = sentinelFor('all');

    await openChatPanel(captainA.page);
    await sendChat(captainA.page, teamSentinel);
    await sendChat(captainA.page, `/all ${allSentinel}`);
    await expect(chatRow(captainA.page, allSentinel)).toBeVisible();

    memberA.frames.length = 0;
    await memberA.page.reload();
    await memberA.draftPage.waitForModal();
    await memberA.draftPage.waitForConnection(20000);
    await openChatPanel(memberA.page);
    await expect(chatRow(memberA.page, teamSentinel)).toHaveAttribute(
      'data-channel',
      'team',
    );
    await expect(chatRow(memberA.page, allSentinel)).toHaveAttribute(
      'data-channel',
      'all',
    );
  });

  test('history for outsiders never carries team chat', async ({ browser }) => {
    test.setTimeout(150000);
    await setUp(browser);
    const teamSentinel = sentinelFor('team');
    const allSentinel = sentinelFor('all');

    await openChatPanel(captainA.page);
    await sendChat(captainA.page, teamSentinel);
    await rightClickHero(memberA.page, AVAILABLE_HERO);
    await memberA.page.getByTestId('herodraft-hero-suggest-pick').click();
    await expect(
      captainA.page.locator(
        `[data-testid^="herodraft-chat-message-"][data-kind="suggest_pick"]`,
      ),
    ).toHaveCount(1);
    await sendChat(captainA.page, `/all ${allSentinel}`);
    await expect(chatRow(captainA.page, allSentinel)).toBeVisible();

    const anonContext = await browser.newContext({ ignoreHTTPSErrors: true });
    extraContexts.push(anonContext);
    const anonPage = await anonContext.newPage();
    const anon: Actor = {
      context: anonContext,
      page: anonPage,
      draftPage: new HeroDraftPage(anonPage),
      frames: [],
    };
    anonPage.on('websocket', (ws) => {
      ws.on('framereceived', (frame) => {
        anon.frames.push(String(frame.payload));
      });
    });

    captainB.frames.length = 0;
    spectator.frames.length = 0;
    await captainB.page.reload();
    await spectator.page.reload();
    await anonPage.goto(`${BASE_URL}/herodraft/${draft.pk}`);

    for (const outsider of [captainB, spectator, anon]) {
      await outsider.draftPage.waitForModal();
      await outsider.draftPage.waitForConnection(20000);
      await expect
        .poll(() => chatHistories(outsider).length, { timeout: 15000 })
        .toBeGreaterThan(0);
      const history = chatHistories(outsider).at(-1)!;
      expect(history.messages!.some((m) => m.body.includes(allSentinel))).toBe(
        true,
      );
      expectNoFrameContains(outsider, teamSentinel);
      expectNoFrameContains(outsider, 'suggest_');
      expectNoSuggestionFrames(outsider);

      await openChatPanel(outsider.page);
      await expect(chatRow(outsider.page, allSentinel)).toBeVisible();
      await expect(chatRow(outsider.page, teamSentinel)).toHaveCount(0);
      await expect(
        outsider.page.locator(
          '[data-testid^="herodraft-chat-message-"][data-kind^="suggest_"]',
        ),
      ).toHaveCount(0);
    }
    expect(lastViewerRole(anon)).toBe('spectator');
  });

  test('mobile sheet lets a member chat', async ({ browser }) => {
    test.setTimeout(120000);
    await setUp(browser, { width: 390, height: 844 });
    const sentinel = sentinelFor('mobile');

    await expect(memberA.page.getByTestId('herodraft-chat-input')).toHaveCount(
      0,
    );
    await memberA.page.getByTestId('herodraft-chat-toggle').click();
    await expect(
      memberA.page.getByTestId('herodraft-chat-sheet'),
    ).toBeVisible();
    await expect(chatInput(memberA.page)).toHaveCount(1);
    await expect(chatInput(memberA.page)).toBeFocused();
    await sendChat(memberA.page, sentinel);

    await openChatPanel(captainA.page);
    await expect(chatRow(captainA.page, sentinel)).toHaveAttribute(
      'data-channel',
      'team',
    );
  });

  test('chat works while paused and Resume stays clickable', async ({
    browser,
  }) => {
    test.setTimeout(120000);
    await setUp(browser);
    const sentinel = sentinelFor('paused');

    await captainA.page.getByTestId('herodraft-pause-btn').click();
    await memberA.draftPage.assertPaused();
    await captainA.draftPage.assertPaused();

    await openChatPanel(memberA.page);
    await sendChat(memberA.page, sentinel);

    await openChatPanel(captainA.page);
    await expect(chatRow(captainA.page, sentinel)).toHaveAttribute(
      'data-channel',
      'team',
    );

    const resume = captainA.page.getByTestId('herodraft-resume-btn');
    await expect(resume).toBeVisible();
    await expect(
      captainA.page.getByTestId('herodraft-chat-panel'),
    ).toBeVisible();
    const hitsResume = await resume.evaluate((el) => {
      const r = el.getBoundingClientRect();
      const hit = document.elementFromPoint(
        r.left + r.width / 2,
        r.top + r.height / 2,
      );
      return hit !== null && el.contains(hit);
    });
    expect(hitsResume).toBe(true);
  });

  test('closed chat previews team messages without blocking heroes', async ({
    browser,
  }) => {
    test.setTimeout(120000);
    await setUp(browser, DESKTOP);
    const sentinel = sentinelFor('preview');
    const page = memberA.page;
    const lines = page.getByTestId('herodraft-chat-preview-line');

    await rightClickHero(page, AVAILABLE_HERO);
    await page.getByTestId('herodraft-hero-suggest-pick').click();
    await expect(lines).toHaveCount(1);
    await sendChat(captainA.page, sentinel);
    await expect(lines).toHaveCount(2);
    await expect(lines.nth(1)).toContainText(sentinel);
    await expect(page.getByTestId('herodraft-chat-panel')).toHaveCount(0);

    const point = await page.evaluate(() => {
      const strip = document.querySelector(
        '[data-testid="herodraft-chat-preview"]',
      );
      if (!strip) return null;
      for (const line of strip.children) {
        const l = line.getBoundingClientRect();
        for (const hero of document.querySelectorAll<HTMLElement>(
          '[data-testid^="herodraft-hero-"][data-hero-id]',
        )) {
          const h = hero.getBoundingClientRect();
          const left = Math.max(l.left, h.left);
          const right = Math.min(l.right, h.right);
          const top = Math.max(l.top, h.top);
          const bottom = Math.min(l.bottom, h.bottom);
          if (right - left > 4 && bottom - top > 4) {
            const x = (left + right) / 2;
            const y = (top + bottom) / 2;
            const hit = document.elementFromPoint(x, y);
            return {
              x,
              y,
              heroId: hero.dataset.heroId,
              hitsHero: hit !== null && hero.contains(hit),
            };
          }
        }
      }
      return null;
    });
    expect(point, 'a hero sits under the preview strip').not.toBeNull();
    expect(point!.hitsHero).toBe(true);
    await page.mouse.click(point!.x, point!.y, { button: 'right' });
    await expect(page.getByTestId('herodraft-hero-suggest-menu')).toBeVisible();
  });

  test('open chat panel lets the grid scroll the Universal row above it', async ({
    browser,
  }) => {
    test.setTimeout(120000);
    await setUp(browser, DESKTOP);
    const page = memberA.page;

    // Stays under the 8-per-10s team limit even if an earlier test used it.
    await openChatPanel(captainA.page);
    for (let n = 0; n < 6; n++) {
      await sendChat(captainA.page, sentinelFor(`fill${n}`));
    }
    await openChatPanel(page);
    await expect(chatRows(page)).toHaveCount(6);

    const panel = page.getByTestId('herodraft-chat-panel');
    const list = page.getByTestId('herodraft-hero-list');
    const universal = page
      .getByTestId('herodraft-attr-grid-all')
      .locator('[data-hero-id]')
      .last();
    const panelTop = (await panel.boundingBox())!.y;
    await expect
      .poll(async () => {
        const box = (await universal.boundingBox())!;
        return box.y + box.height;
      })
      .toBeGreaterThan(panelTop);
    await expect
      .poll(() => list.evaluate((el) => el.scrollHeight - el.clientHeight))
      .toBeGreaterThan(0);

    await list.hover({ position: { x: 600, y: 50 } });
    await page.mouse.wheel(0, 2000);
    await expect
      .poll(async () => {
        const box = (await universal.boundingBox())!;
        return box.y + box.height;
      })
      .toBeLessThanOrEqual(panelTop);

    const box = (await universal.boundingBox())!;
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2, {
      button: 'right',
    });
    await expect(page.getByTestId('herodraft-hero-suggest-menu')).toBeVisible();
    await expect(panel).toBeVisible();
  });

  test('logging out stops team delivery and clears the log', async ({
    browser,
  }) => {
    test.setTimeout(120000);
    await setUp(browser);
    const before = sentinelFor('before');
    const after = sentinelFor('after');

    await openChatPanel(captainA.page);
    await sendChat(captainA.page, before);
    await openChatPanel(memberA.page);
    await expect(chatRow(memberA.page, before)).toBeVisible();

    const res = await memberA.context.request.get(`${API_URL}/logout`, {
      maxRedirects: 0,
      failOnStatusCode: false,
    });
    expect(res.status()).toBeLessThan(400);

    memberA.frames.length = 0;
    await sendChat(captainA.page, after);
    await expect(chatRow(captainA.page, after)).toBeVisible();

    await expect
      .poll(() => lastViewerRole(memberA), { timeout: 15000 })
      .toBe('spectator');
    await allChatBarrier(captainA, [memberA]);
    expectNoFrameContains(memberA, after);

    await openChatPanel(memberA.page);
    await expect(chatRow(memberA.page, before)).toHaveCount(0);
    await expect(chatRow(memberA.page, after)).toHaveCount(0);
  });

  interface TurnRoles {
    firstCaptain: Actor;
    firstMember: Actor;
    secondCaptain: Actor;
    secondMember: Actor;
  }

  /** Splits the actors by pick order; rounds 1-2 belong to the first team. */
  async function turnRoles(browser: Browser): Promise<TurnRoles> {
    const teamAUsers = new Set([teamA.captain.pk, ...teamA.member_pks]);
    const memberBPk = teamB.member_pks.find(
      (pk) => pk !== teamB.captain.pk && !teamAUsers.has(pk),
    );
    if (memberBPk === undefined) {
      throw new Error(`${teamB.team_name} has no non-captain member`);
    }
    const memberB = await newActor(browser, (c) => loginAsUser(c, memberBPk));
    extraContexts.push(memberB.context);
    await openDraft(memberB, draft.pk);
    expect(lastViewerRole(memberB)).toBe('member');

    return teamA.is_first_pick
      ? {
          firstCaptain: captainA,
          firstMember: memberA,
          secondCaptain: captainB,
          secondMember: memberB,
        }
      : {
          firstCaptain: captainB,
          firstMember: memberB,
          secondCaptain: captainA,
          secondMember: memberA,
        };
  }

  test('demo suggestion preview leaves chat closable without drafting', async ({
    browser,
  }) => {
    test.setTimeout(120000);
    await setUp(browser);
    const { firstCaptain, firstMember, secondCaptain, secondMember } =
      await turnRoles(browser);

    for (const [captain, member, isActingCaptain] of [
      [firstCaptain, firstMember, true],
      [secondCaptain, secondMember, false],
    ] as const) {
      await suggestHero(member, AVAILABLE_HERO, 'ban');
      await openChatPanel(captain.page);
      await captain.draftPage.previewChatSuggestion(
        'suggest_ban',
        AVAILABLE_HERO,
        isActingCaptain,
      );
      await expect(
        captain.page.getByTestId('herodraft-confirm-dialog'),
      ).toBeHidden();
      await captain.page.getByTestId('herodraft-chat-toggle').click();
      await expect(
        captain.page.getByTestId('herodraft-chat-panel'),
      ).toBeHidden();
      await captain.draftPage.assertHeroAvailable(AVAILABLE_HERO);
      await captain.draftPage.assertRoundActive(1);
    }
  });

  test('captain on turn confirms a chat suggestion', async ({ browser }) => {
    test.setTimeout(120000);
    await setUp(browser);
    const { firstCaptain, firstMember } = await turnRoles(browser);
    const OTHER_HERO = 3;
    const page = firstCaptain.page;
    const dialog = page.getByTestId('herodraft-confirm-dialog');

    await suggestHero(firstMember, AVAILABLE_HERO, 'ban');
    await suggestHero(firstMember, OTHER_HERO, 'ban');
    await openChatPanel(page);

    await suggestionChip(page, AVAILABLE_HERO, 'ban').click();
    await expect(dialog).toBeVisible();
    await expect(page.getByTestId('herodraft-confirm-title')).toHaveText(
      'Ban this hero?',
    );
    const confirmedHero = page.getByTestId('herodraft-confirm-hero');
    await expect(confirmedHero).toHaveText(AVAILABLE_HERO_NAME);
    await expect(confirmedHero.locator('img')).toHaveAttribute(
      'src',
      AVAILABLE_HERO_ICON,
    );
    await firstCaptain.draftPage.confirmHeroSelection();
    await expect(dialog).toBeHidden();
    await firstCaptain.draftPage.assertRoundCompleted(1);
    await firstCaptain.draftPage.assertHeroUnavailable(AVAILABLE_HERO);
    await firstCaptain.draftPage.assertRoundActive(2);

    // Confirming in the dialog keeps the chat open.
    await expect(page.getByTestId('herodraft-chat-panel')).toBeVisible();

    // Round 2 is still this captain's ban, so only the drafted hero is refused.
    await suggestionChip(page, AVAILABLE_HERO, 'ban').click();
    await firstCaptain.draftPage.assertHeroSelected(AVAILABLE_HERO);
    await expect(dialog).toHaveCount(0);

    await suggestionChip(page, OTHER_HERO, 'ban').click();
    await expect(dialog).toBeVisible();
    await firstCaptain.draftPage.cancelHeroSelection();
    await expect(dialog).toBeHidden();
    await firstCaptain.draftPage.assertRoundActive(2);
    await firstCaptain.draftPage.assertHeroAvailable(OTHER_HERO);
    await expect(page.getByTestId('herodraft-chat-panel')).toBeVisible();

    await page.getByTestId('herodraft-history-btn').click();
    const history = page
      .getByRole('dialog')
      .filter({ hasText: 'Draft History' });
    await expect(history).toBeVisible();
    await expect(history).toContainText(`Ban 1: ${AVAILABLE_HERO_NAME}`);
    await expect(history.locator('img')).toHaveAttribute(
      'src',
      AVAILABLE_HERO_ICON,
    );
  });

  test('chat suggestion only selects the hero for viewers not on turn', async ({
    browser,
  }) => {
    test.setTimeout(120000);
    await setUp(browser);
    const { firstCaptain, firstMember, secondCaptain, secondMember } =
      await turnRoles(browser);
    const SECOND_HERO = 3;

    await suggestHero(firstMember, AVAILABLE_HERO, 'ban');
    await suggestHero(secondMember, SECOND_HERO, 'ban');

    await openChatPanel(firstMember.page);
    await suggestionChip(firstMember.page, AVAILABLE_HERO, 'ban').click();
    await firstMember.draftPage.assertHeroSelected(AVAILABLE_HERO);
    await expect(
      firstMember.page.getByTestId('herodraft-confirm-dialog'),
    ).toHaveCount(0);

    await openChatPanel(secondCaptain.page);
    await suggestionChip(secondCaptain.page, SECOND_HERO, 'ban').click();
    await secondCaptain.draftPage.assertHeroSelected(SECOND_HERO);
    await expect(
      secondCaptain.page.getByTestId('herodraft-confirm-dialog'),
    ).toHaveCount(0);

    await firstCaptain.page.getByTestId('herodraft-pause-btn').click();
    await firstCaptain.draftPage.assertPaused();
    await openChatPanel(firstCaptain.page);
    await suggestionChip(firstCaptain.page, AVAILABLE_HERO, 'ban').click();
    await firstCaptain.draftPage.assertHeroSelected(AVAILABLE_HERO);
    await expect(
      firstCaptain.page.getByTestId('herodraft-confirm-dialog'),
    ).toHaveCount(0);
    await firstCaptain.draftPage.assertHeroAvailable(AVAILABLE_HERO);
  });

  test('hero grid tint follows the team on turn', async ({ browser }) => {
    test.setTimeout(150000);
    await setUp(browser);
    const roles = await turnRoles(browser);
    const firstTeam = [roles.firstCaptain, roles.firstMember];
    const secondTeam = [roles.secondCaptain, roles.secondMember];
    const everyone = [...firstTeam, ...secondTeam, spectator];
    const grid = (a: Actor) => a.page.getByTestId('herodraft-hero-grid');

    async function expectTint(
      round: number,
      onTurn: Actor[],
      action: 'pick' | 'ban',
    ): Promise<void> {
      for (const actor of everyone) {
        await actor.draftPage.assertRoundActive(round);
        if (onTurn.includes(actor)) {
          await expect(grid(actor)).toHaveClass(tintClass(action));
        } else {
          await expect(grid(actor)).not.toHaveClass(TINT_CLASS);
        }
      }
    }

    await expectTint(1, firstTeam, 'ban');

    // Captains mode: F F S S F S S bans, then F picks at round 8.
    const banners = [
      roles.firstCaptain,
      roles.firstCaptain,
      roles.secondCaptain,
      roles.secondCaptain,
      roles.firstCaptain,
      roles.secondCaptain,
      roles.secondCaptain,
    ];
    for (const [i, captain] of banners.entries()) {
      await submitPickViaApi(captain, draft.pk, i + 1);
      if (i === 1) await expectTint(3, secondTeam, 'ban');
    }

    await expectTint(8, firstTeam, 'pick');
  });
});

type SuggestKind = 'pick' | 'ban';

function suggesters(page: Page, heroId: number, kind: SuggestKind): Locator {
  return page.getByTestId(`herodraft-hero-${heroId}-${kind}-suggesters`);
}

function anySuggesters(page: Page): Locator {
  return page.locator(
    '[data-testid$="-pick-suggesters"], [data-testid$="-ban-suggesters"]',
  );
}

async function suggest(
  actor: Actor,
  heroId: number,
  kind: SuggestKind,
): Promise<void> {
  await rightClickHero(actor.page, heroId);
  const menu = actor.page.getByTestId('herodraft-hero-suggest-menu');
  await expect(menu).toBeVisible();
  await actor.page.getByTestId(`herodraft-hero-suggest-${kind}`).click();
  await expect(menu).toBeHidden();
}

test.describe('@cicd HeroDraft suggestion badges', () => {
  let draft: DraftInfo;
  let first: DraftTeamInfo;
  let second: DraftTeamInfo;
  let captainF: Actor;
  let membersF: Actor[];
  let captainS: Actor;
  let spectator: Actor;

  /** First-pick team (bans round 1) gets its captain and three members. */
  async function setUp(browser: Browser): Promise<void> {
    const setupContext = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      draft = await fetchDraft(setupContext);
    } finally {
      await setupContext.close();
    }
    first =
      draft.draft_teams.find((t) => t.is_first_pick) ?? draft.draft_teams[0];
    second = draft.draft_teams.find((t) => t !== first)!;
    const secondUsers = new Set([second.captain.pk, ...second.member_pks]);
    const memberPks = first.member_pks
      .filter((pk) => pk !== first.captain.pk && !secondUsers.has(pk))
      .slice(0, 3);
    if (memberPks.length < 3) {
      throw new Error(
        `${first.team_name} has fewer than 3 non-captain members`,
      );
    }

    captainF = await newActor(browser, (c) => loginAsUser(c, first.captain.pk));
    captainS = await newActor(browser, (c) =>
      loginAsUser(c, second.captain.pk),
    );
    membersF = [];
    for (const pk of memberPks) {
      membersF.push(await newActor(browser, (c) => loginAsUser(c, pk)));
    }
    spectator = await newActor(browser, loginUser);

    // Captains first, as in the chat suite.
    await openDraft(captainF, draft.pk);
    await openDraft(captainS, draft.pk);
    for (const m of membersF) await openDraft(m, draft.pk);
    await openDraft(spectator, draft.pk);
    for (const a of [captainF, ...membersF]) {
      expect(lastViewerRole(a)).toBe('member');
    }
    await captainF.draftPage.assertRoundActive(1);
    expect(await captainF.draftPage.getCurrentAction()).toBe('ban');
  }

  test.afterEach(async ({ browser }) => {
    for (const actor of [captainF, captainS, spectator, ...(membersF ?? [])]) {
      await actor?.context.close().catch(() => {});
    }
    if (draft) await waitForCaptainsDisconnected(browser, draft.pk);
  });

  /** Submits the active captain's ban/pick and waits for the next round. */
  async function submit(
    captain: Actor,
    heroId: number,
    round: number,
  ): Promise<void> {
    await captain.draftPage.assertRoundActive(round);
    await expect(
      captain.page.getByTestId(`herodraft-hero-${heroId}`),
    ).toHaveAttribute('data-hero-disabled', 'false');
    await captain.draftPage.clickHero(heroId);
    await captain.draftPage.confirmHeroSelection();
    await captain.draftPage.assertRoundHeroId(round, heroId);
  }

  test('suggester stacks reach only the suggesting team', async ({
    browser,
  }) => {
    test.setTimeout(150000);
    await setUp(browser);
    const [m1, m2, m3] = membersF;
    const BAN_TARGET = 5;
    const PICK_TARGET = 6;
    const OTHER_TEAM_TARGET = 7;

    const banners = [m1, m2, m3, captainF];
    for (const [n, actor] of banners.entries()) {
      await suggest(actor, BAN_TARGET, 'ban');
      await expect(suggesters(m1.page, BAN_TARGET, 'ban')).toHaveAttribute(
        'data-count',
        String(n + 1),
      );
    }
    await suggest(m1, PICK_TARGET, 'pick');
    await suggest(captainS, OTHER_TEAM_TARGET, 'ban');

    for (const viewer of [captainF, m2]) {
      const ban = suggesters(viewer.page, BAN_TARGET, 'ban');
      await expect(ban).toHaveAttribute('data-count', '4');
      await expect(ban.locator(':scope > *')).toHaveCount(4);
      await expect(
        viewer.page.getByTestId(
          `herodraft-hero-${BAN_TARGET}-ban-suggesters-more`,
        ),
      ).toHaveText('+1');
      await expect(suggesters(viewer.page, BAN_TARGET, 'pick')).toHaveCount(0);
      await expect(
        suggesters(viewer.page, PICK_TARGET, 'pick'),
      ).toHaveAttribute('data-count', '1');
      await expect(
        viewer.page.getByTestId(
          `herodraft-hero-${PICK_TARGET}-pick-suggesters-more`,
        ),
      ).toHaveCount(0);

      // First-pick team's ban turn: only ban suggestions are emphasized.
      await expect(
        viewer.page.getByTestId(`herodraft-hero-${BAN_TARGET}`),
      ).toHaveAttribute('data-hero-emphasis', 'ban');
      await expect(
        viewer.page.getByTestId(`herodraft-hero-${PICK_TARGET}`),
      ).not.toHaveAttribute('data-hero-emphasis', /.*/);
    }

    // Pick badges sit top-left, ban badges bottom-right.
    const heroBox = (await captainF.page
      .getByTestId(`herodraft-hero-${PICK_TARGET}`)
      .boundingBox())!;
    const pickBox = (await suggesters(
      captainF.page,
      PICK_TARGET,
      'pick',
    ).boundingBox())!;
    expect(pickBox.x + pickBox.width / 2).toBeLessThan(
      heroBox.x + heroBox.width / 2,
    );
    expect(pickBox.y + pickBox.height / 2).toBeLessThan(
      heroBox.y + heroBox.height / 2,
    );
    const banHeroBox = (await captainF.page
      .getByTestId(`herodraft-hero-${BAN_TARGET}`)
      .boundingBox())!;
    const banBox = (await suggesters(
      captainF.page,
      BAN_TARGET,
      'ban',
    ).boundingBox())!;
    expect(banBox.x + banBox.width / 2).toBeGreaterThan(
      banHeroBox.x + banHeroBox.width / 2,
    );
    expect(banBox.y + banBox.height / 2).toBeGreaterThan(
      banHeroBox.y + banHeroBox.height / 2,
    );

    // The second-pick team sees its own badge but no emphasis off-turn.
    await expect(
      suggesters(captainS.page, OTHER_TEAM_TARGET, 'ban'),
    ).toHaveAttribute('data-count', '1');
    await expect(
      captainS.page.getByTestId(`herodraft-hero-${OTHER_TEAM_TARGET}`),
    ).not.toHaveAttribute('data-hero-emphasis', /.*/);

    await allChatBarrier(m1, [captainS, spectator]);
    await allChatBarrier(captainS, [captainF, m1]);
    await expect(anySuggesters(spectator.page)).toHaveCount(0);
    await expect(anySuggesters(captainS.page)).toHaveCount(1);
    for (const viewer of [captainF, m1]) {
      await expect(
        suggesters(viewer.page, OTHER_TEAM_TARGET, 'ban'),
      ).toHaveCount(0);
    }

    await submit(captainF, BAN_TARGET, 1);
    for (const viewer of [captainF, m1, m2, m3]) {
      await viewer.draftPage.assertHeroUnavailable(BAN_TARGET);
      await expect(suggesters(viewer.page, BAN_TARGET, 'ban')).toHaveCount(0);
      await expect(
        viewer.page.getByTestId(`herodraft-hero-${BAN_TARGET}`),
      ).not.toHaveAttribute('data-hero-emphasis', /.*/);
      await expect(
        suggesters(viewer.page, PICK_TARGET, 'pick'),
      ).toHaveAttribute('data-count', '1');
    }
  });

  test('pick round hides ban stacks and emphasizes pick suggestions', async ({
    browser,
  }) => {
    test.setTimeout(180000);
    await setUp(browser);
    const [m1, m2] = membersF;
    const BOTH = 10;
    const BAN_ONLY = 11;

    await suggest(m1, BOTH, 'pick');
    await suggest(m1, BOTH, 'ban');
    await suggest(m2, BAN_ONLY, 'ban');
    for (const [heroId, kind] of [
      [BOTH, 'pick'],
      [BOTH, 'ban'],
      [BAN_ONLY, 'ban'],
    ] as const) {
      await expect(suggesters(captainF.page, heroId, kind)).toHaveAttribute(
        'data-count',
        '1',
      );
    }
    for (const heroId of [BOTH, BAN_ONLY]) {
      await expect(
        captainF.page.getByTestId(`herodraft-hero-${heroId}`),
      ).toHaveAttribute('data-hero-emphasis', 'ban');
    }

    // Captains mode: F F S S F S S bans, then F picks in round 8.
    const bans: Array<[Actor, number]> = [
      [captainF, 12],
      [captainF, 13],
      [captainS, 14],
      [captainS, 15],
      [captainF, 16],
      [captainS, 17],
      [captainS, 18],
    ];
    for (const [n, [captain, heroId]] of bans.entries()) {
      await submit(captain, heroId, n + 1);
    }
    await m1.draftPage.assertRoundActive(8);
    expect(await m1.draftPage.getCurrentAction()).toBe('pick');

    for (const viewer of [captainF, m1, m2]) {
      await expect(suggesters(viewer.page, BOTH, 'pick')).toHaveAttribute(
        'data-count',
        '1',
      );
      await expect(suggesters(viewer.page, BOTH, 'ban')).toHaveCount(0);
      await expect(suggesters(viewer.page, BAN_ONLY, 'ban')).toHaveCount(0);
      await expect(
        viewer.page.getByTestId(`herodraft-hero-${BOTH}`),
      ).toHaveAttribute('data-hero-emphasis', 'pick');
      await expect(
        viewer.page.getByTestId(`herodraft-hero-${BAN_ONLY}`),
      ).not.toHaveAttribute('data-hero-emphasis', /.*/);
    }
  });

  test('withdrawing a suggestion removes only your own badge', async ({
    browser,
  }) => {
    test.setTimeout(150000);
    await setUp(browser);
    const [m1, m2] = membersF;
    const SHARED = 20;
    const THEIRS = 21;
    const BAN_TARGET = 22;

    await suggest(m1, SHARED, 'pick');
    await expect(suggesters(m2.page, SHARED, 'pick')).toHaveAttribute(
      'data-count',
      '1',
    );
    await suggest(m2, SHARED, 'pick');
    await suggest(m2, THEIRS, 'pick');
    await suggest(m1, BAN_TARGET, 'ban');
    for (const viewer of [captainF, m1]) {
      await expect(suggesters(viewer.page, SHARED, 'pick')).toHaveAttribute(
        'data-count',
        '2',
      );
      await expect(suggesters(viewer.page, THEIRS, 'pick')).toHaveAttribute(
        'data-count',
        '1',
      );
      await expect(suggesters(viewer.page, BAN_TARGET, 'ban')).toHaveAttribute(
        'data-count',
        '1',
      );
    }

    const menu = m1.page.getByTestId('herodraft-hero-suggest-menu');

    // Someone else's suggestion offers no remove item.
    await rightClickHero(m1.page, THEIRS);
    await expect(menu).toBeVisible();
    await expect(
      m1.page.getByTestId('herodraft-hero-suggest-pick'),
    ).toBeVisible();
    await expect(
      m1.page.getByTestId('herodraft-hero-unsuggest-pick'),
    ).toHaveCount(0);
    await expect(
      m1.page.getByTestId('herodraft-hero-unsuggest-ban'),
    ).toHaveCount(0);
    await m1.page.keyboard.press('Escape');
    await expect(menu).toBeHidden();

    await rightClickHero(m1.page, SHARED);
    await expect(menu).toBeVisible();
    await expect(
      m1.page.getByTestId('herodraft-hero-suggest-pick'),
    ).toHaveCount(0);
    await expect(
      m1.page.getByTestId('herodraft-hero-suggest-ban'),
    ).toBeVisible();
    await m1.page.getByTestId('herodraft-hero-unsuggest-pick').click();
    await expect(menu).toBeHidden();

    for (const viewer of [captainF, m1, m2]) {
      await expect(suggesters(viewer.page, SHARED, 'pick')).toHaveAttribute(
        'data-count',
        '1',
      );
    }
    await expect(suggesters(m2.page, THEIRS, 'pick')).toHaveAttribute(
      'data-count',
      '1',
    );

    await rightClickHero(m1.page, BAN_TARGET);
    await expect(menu).toBeVisible();
    await expect(m1.page.getByTestId('herodraft-hero-suggest-ban')).toHaveCount(
      0,
    );
    await m1.page.getByTestId('herodraft-hero-unsuggest-ban').click();
    await expect(menu).toBeHidden();
    for (const viewer of [captainF, m1, m2]) {
      await expect(suggesters(viewer.page, BAN_TARGET, 'ban')).toHaveCount(0);
    }

    await openChatPanel(captainF.page);
    const withdrawals = captainF.page.locator(
      '[data-testid^="herodraft-chat-withdrawal-"]',
    );
    await expect(withdrawals).toHaveCount(2);
    for (const [heroId, kind, label] of [
      [SHARED, 'unsuggest_pick', 'PICK'],
      [BAN_TARGET, 'unsuggest_ban', 'BAN'],
    ] as const) {
      const row = captainF.page.locator(
        `[data-testid^="herodraft-chat-message-"][data-kind="${kind}"][data-hero-id="${heroId}"]`,
      );
      await expect(row).toHaveCount(1);
      const body = row.locator('[data-testid^="herodraft-chat-withdrawal-"]');
      await expect(body).toContainText('removed');
      await expect(body).toContainText(label);
    }

    // Withdrawn suggestions can be made again.
    await rightClickHero(m1.page, SHARED);
    await expect(
      m1.page.getByTestId('herodraft-hero-suggest-pick'),
    ).toBeVisible();
    await m1.page.keyboard.press('Escape');
    await expect(menu).toBeHidden();

    await allChatBarrier(m1, [captainS, spectator]);
    for (const outsider of [captainS, spectator]) {
      expectNoFrameContains(outsider, 'unsuggest_');
      await expect(anySuggesters(outsider.page)).toHaveCount(0);
    }
  });
});
