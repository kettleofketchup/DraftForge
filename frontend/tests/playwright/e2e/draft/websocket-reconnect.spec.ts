/**
 * WebSocket Reconnection Tests
 *
 * Tests that the team draft WebSocket automatically reconnects after
 * server-initiated disconnects, replays initial_events, and restores
 * draft state. Uses the kill-ws test endpoint to simulate WS drops.
 *
 * Uses serial execution because tests share WebSocket state and the
 * reconnect flow is order-dependent.
 *
 * Tournament: 'draft_ws_reconnect' (snake draft, in-progress, 0 picks). Its own draft:
 * killDraftWebSocket closes every socket on the draft, so sharing one would drop other
 * specs' sockets.
 */

import {
  DraftWebSocketHelper,
  expect,
  getTournamentByKey,
  killDraftWebSocket,
  test,
  TournamentPage,
} from '../../fixtures';

interface TournamentWithDraft {
  pk: number;
  name: string;
  draft?: { pk: number };
  teams: Array<{
    pk: number;
    name: string;
    captain: number;
    draft_order: number;
  }>;
}

test.describe.serial('WebSocket Reconnection', () => {
  let tournamentPk: number;
  let draftPk: number;

  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });

    const result = await getTournamentByKey(context, 'draft_ws_reconnect');
    if (!result) {
      throw new Error('Could not find draft_ws_reconnect tournament');
    }

    const tournament = result as unknown as TournamentWithDraft;
    tournamentPk = tournament.pk;
    draftPk = tournament.draft?.pk ?? 0;

    if (!draftPk) {
      throw new Error(
        `No draft PK in tournament response (keys: ${Object.keys(tournament).join(', ')})`,
      );
    }

    console.log(`Tournament: pk=${tournamentPk}, Draft: pk=${draftPk}`);
    await context.close();
  });

  async function openDraftWithWS(
    page: Parameters<Parameters<typeof test>[2]>[0]['page'],
    wsHelper: DraftWebSocketHelper,
  ): Promise<void> {
    const tournamentPage = new TournamentPage(page);
    await tournamentPage.goto(tournamentPk);
    await tournamentPage.clickTeamsTab();
    await tournamentPage.clickStartDraft();
    await tournamentPage.waitForDraftModal();
    await wsHelper.waitForConnection();
    // Wait for initial_events to be received (WS open != message received)
    await wsHelper.waitForMessage('initial_events');
  }

  test('@cicd reconnects automatically after server kills WebSocket', async ({
    page,
    context,
    loginAdmin,
  }) => {
    await loginAdmin();

    const wsHelper = new DraftWebSocketHelper(page);
    await openDraftWithWS(page, wsHelper);

    wsHelper.assertSingleConnection();
    const initialCount = wsHelper.connectionCount;

    const killed = await killDraftWebSocket(context, draftPk);
    expect(killed).toBe(true);

    await wsHelper.waitForReconnect();

    expect(wsHelper.connectionCount).toBeGreaterThan(initialCount);
    expect(wsHelper.activeConnectionCount).toBe(1);
  });

  test('@cicd receives initial_state with draft_state after reconnect', async ({
    page,
    context,
    loginAdmin,
  }) => {
    await loginAdmin();

    const wsHelper = new DraftWebSocketHelper(page);
    await openDraftWithWS(page, wsHelper);

    // First connection: draft_state arrives in initial_state, not initial_events
    const firstInitial = wsHelper.messagesOfType('initial_state');
    expect(firstInitial.length).toBe(1);
    expect(firstInitial[0].draft_state).toBeDefined();
    expect(
      wsHelper.messagesOfType('initial_events')[0].draft_state,
    ).toBeUndefined();

    await killDraftWebSocket(context, draftPk);
    await wsHelper.waitForReconnect();

    await expect
      .poll(() => wsHelper.messagesOfType('initial_state').length, {
        message: 'Expected 2 initial_state messages (connect + reconnect)',
        timeout: 10000,
      })
      .toBeGreaterThanOrEqual(2);

    const allInitial = wsHelper.messagesOfType('initial_state');
    const reconnectMsg = allInitial[allInitial.length - 1];
    expect(reconnectMsg.draft_state).toBeDefined();
  });

  test('@cicd draft state is consistent after reconnect', async ({
    page,
    context,
    loginAdmin,
  }) => {
    await loginAdmin();

    const wsHelper = new DraftWebSocketHelper(page);
    await openDraftWithWS(page, wsHelper);

    const firstInitial = wsHelper.messagesOfType('initial_state')[0];
    const firstDraftState = firstInitial.draft_state as Record<string, unknown>;
    expect(firstDraftState).toBeDefined();

    await killDraftWebSocket(context, draftPk);
    await wsHelper.waitForReconnect();

    await expect
      .poll(() => wsHelper.messagesOfType('initial_state').length, {
        timeout: 10000,
      })
      .toBeGreaterThanOrEqual(2);

    const allInitial = wsHelper.messagesOfType('initial_state');
    const reconnectDraftState = allInitial[allInitial.length - 1]
      .draft_state as Record<string, unknown>;

    expect(reconnectDraftState).toBeDefined();

    expect(reconnectDraftState.pk).toBe(firstDraftState.pk);
    expect(reconnectDraftState.draft_style).toBe(firstDraftState.draft_style);
    const firstRounds = firstDraftState.draft_rounds as unknown[];
    const reconnectRounds = reconnectDraftState.draft_rounds as unknown[];
    expect(reconnectRounds?.length).toBe(firstRounds?.length);
  });

  test('@cicd no toasts appear from initial_events on reconnect', async ({
    page,
    context,
    loginAdmin,
  }) => {
    await loginAdmin();

    const wsHelper = new DraftWebSocketHelper(page);
    await openDraftWithWS(page, wsHelper);

    await page
      .locator('[data-sonner-toast]')
      .all()
      .then((toasts) =>
        Promise.all(toasts.map((t) => t.click().catch(() => {}))),
      );
    await page.waitForTimeout(500);

    await killDraftWebSocket(context, draftPk);
    await wsHelper.waitForReconnect();

    await expect
      .poll(() => wsHelper.messagesOfType('initial_events').length, {
        timeout: 10000,
      })
      .toBeGreaterThanOrEqual(2);

    // No toasts should appear from replayed initial_events
    // (only live draft_event messages trigger toasts)
    await wsHelper.assertNoToast(2000);
  });

  test('@cicd survives multiple consecutive disconnects', async ({
    page,
    context,
    loginAdmin,
  }) => {
    await loginAdmin();

    const wsHelper = new DraftWebSocketHelper(page);
    await openDraftWithWS(page, wsHelper);

    for (let i = 0; i < 3; i++) {
      const countBefore = wsHelper.connectionCount;
      const msgCountBefore = wsHelper.messagesOfType('initial_events').length;

      await killDraftWebSocket(context, draftPk);
      await wsHelper.waitForReconnect(20000);
      expect(wsHelper.connectionCount).toBeGreaterThan(countBefore);

      // Wait for the reconnected socket's initial_events before killing again
      await expect
        .poll(() => wsHelper.messagesOfType('initial_events').length, {
          timeout: 10000,
        })
        .toBeGreaterThan(msgCountBefore);
    }

    expect(wsHelper.activeConnectionCount).toBe(1);

    const initialMessages = wsHelper.messagesOfType('initial_events');
    // At least 4: 1 initial + 3 reconnects
    expect(initialMessages.length).toBeGreaterThanOrEqual(4);
  });

  test('@cicd close events recorded for each disconnect', async ({
    page,
    context,
    loginAdmin,
  }) => {
    await loginAdmin();

    const wsHelper = new DraftWebSocketHelper(page);
    await openDraftWithWS(page, wsHelper);

    expect(wsHelper.closeCount).toBe(0);

    await killDraftWebSocket(context, draftPk);
    await wsHelper.waitForReconnect();

    expect(wsHelper.closeCount).toBeGreaterThanOrEqual(1);
  });
});
