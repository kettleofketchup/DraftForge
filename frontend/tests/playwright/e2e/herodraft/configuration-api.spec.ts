import { loginAsUser } from '../../fixtures/auth';
import { API_URL, BASE_URL } from '../../fixtures/base-url';
import {
  configureScenarioEvent,
  createConfigurationDraft,
  expect,
  productPost,
  startConfigurationDraft,
  test,
} from '../../fixtures/herodraft-configuration';

test.describe('@cicd configuration ordinary APIs (synthetic only, not tournament eligibility)', () => {
  test('six-player owner propagation, independent create/WS/choice/pick/complete/reset', async ({
    context,
    page,
    configurationScenario,
  }) => {
    const scenario = await configurationScenario('revision_reset');
    expect(scenario.synthetic_only).toBe(true);
    expect(scenario.draft_config).toBeNull();
    await configureScenarioEvent(context, scenario);
    const owner = await context.request.get(
      `${API_URL}/tournaments/${scenario.tournament_id}/`,
    );
    expect(owner.ok()).toBe(true);
    const tournament = await owner.json();
    expect(tournament.game_type).toBe(2);
    expect(tournament.draft_options.hero_draft_config).toEqual(
      scenario.selection,
    );
    const event = await context.request.get(
      `${API_URL}/events/${scenario.event_id}/`,
    );
    expect((await event.json()).people_per_team).toBe(6);
    const draft = await createConfigurationDraft(context, scenario);
    expect(draft.draft_config.game_type).toBe(2);
    expect(draft.draft_config.catalog_key).toBe('synthetic-deadlock');
    expect(draft.configuration_revision).toBe(1);
    const independent = await context.request.get(
      `${API_URL}/herodraft/${draft.id}/`,
    );
    expect((await independent.json()).draft_config).toEqual(draft.draft_config);

    await page.goto(BASE_URL);
    const snapshot = await page.evaluate(async (id) => {
      const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
      return new Promise<unknown>((resolve, reject) => {
        const socket = new WebSocket(
          `${protocol}//${location.host}/api/herodraft/${id}/`,
        );
        socket.onerror = () => reject(new Error('ordinary WebSocket failed'));
        socket.onmessage = (event) => {
          const message = JSON.parse(event.data);
          if (message.type === 'initial_state') {
            socket.close();
            resolve(message.draft_state.draft_config);
          }
        };
      });
    }, draft.id);
    expect(snapshot).toEqual(draft.draft_config);

    let state = await startConfigurationDraft(context, scenario, draft);
    const path = `/herodraft/${draft.id}`;
    const count = state.rounds.length;
    expect(count).toBe(16);
    for (let index = 0; index < count; index++) {
      const active = state.rounds.find((round) => round.state === 'active')!;
      const team = state.draft_teams.find(
        (team) => team.id === active.draft_team,
      )!;
      await loginAsUser(context, team.captain!.pk);
      state = await productPost(context, `${path}/submit-pick/`, {
        hero_id: index + 1,
      });
    }
    expect(state.state).toBe('completed');
    expect(
      state.rounds.filter((round) => round.state === 'completed'),
    ).toHaveLength(16);
    expect(state.rounds[0].hero_id).toBe(1);
    await loginAsUser(context, scenario.staff_id);
    const reset = await productPost(context, `${path}/reset/`);
    expect(reset.configuration_revision).toBe(2);
    expect(reset.draft_config).toEqual(draft.draft_config);
    expect(reset.rounds).toEqual([]);
    expect(reset.state).toBe('waiting_for_captains');
    const publicOptions = await context.request.get(
      `${API_URL}/herodraft/options/?game_type=2`,
    );
    expect((await publicOptions.json()).presets).toEqual([]);
  });
});
