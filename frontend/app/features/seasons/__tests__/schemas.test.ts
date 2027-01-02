import { describe, expect, it } from 'vitest';
import {
  SeasonDetailSchema,
  SeasonListOutSchema,
  SeasonMatchListSchema,
  SeasonTeamListSchema,
  StandingsOutSchema,
  seasonConfigFromTemplate,
  seasonFormDefaults,
  seasonFormFromDetail,
  toDate,
  toSeasonCreate,
  toSeasonUpdate,
  toTemplateWrite,
} from '../schemas';
import {
  member,
  notificationConfig,
  seasonDetail,
  seasonList,
  seasonListItem,
  seasonMatch,
  seasonTeam,
  seasonTemplate,
  standings,
  standingsRow,
  teamSlim,
} from './fixtures';

describe('season schemas', () => {
  it('fills both MMR caps from a season and diffs them', () => {
    const season = seasonDetail({
      status: 'draft',
      team_mmr_total_cap: 25000,
      player_mmr_cap: null,
    });
    const values = seasonFormFromDetail(season);
    expect(values.team_mmr_total_cap).toBe(25000);
    expect(values.player_mmr_cap).toBeNull();
    expect(toSeasonUpdate(values, season)).toEqual({});
    expect(
      toSeasonUpdate(
        { ...values, team_mmr_total_cap: null, player_mmr_cap: 6500 },
        season,
      ),
    ).toEqual({ team_mmr_total_cap: null, player_mmr_cap: 6500 });
  });

  it('omits tiebreakers and keeps template_id when a template is chosen', () => {
    const body = toSeasonCreate(seasonFormDefaults('UTC'), 4);
    expect(body.template_id).toBe(4);
    expect('tiebreakers' in body).toBe(false);
  });

  it('sends neither template_id nor tiebreakers without a template', () => {
    const body = toSeasonCreate(seasonFormDefaults('UTC'));
    expect('template_id' in body).toBe(false);
    expect('tiebreakers' in body).toBe(false);
  });

  it('keeps custom tiebreakers when only the template name changes', () => {
    const template = seasonTemplate(4);
    const values = {
      ...seasonConfigFromTemplate(template),
      name: 'Renamed',
      description: '',
      is_default: false,
    };
    expect(toTemplateWrite(values, template, null)).toEqual({
      name: 'Renamed',
      description: '',
      is_default: false,
      roster_min: 6,
      roster_max: 9,
      team_mmr_total_cap: 30000,
      player_mmr_cap: null,
      format: 'swiss',
      swiss_rounds: 5,
      match_best_of: 2,
      points_model: 'three_one_zero',
      tiebreakers: ['coin_flip_seed', 'game_wins'],
      match_weekday: 6,
      match_time: '20:30:00',
      timezone: 'Europe/Berlin',
      reschedule_window_days: 5,
      playoff_size: 4,
      playoff_best_of: 5,
      notifications: null,
    });
    expect(
      toTemplateWrite(
        { ...values, format: 'single_round_robin' },
        template,
        null,
      ).tiebreakers,
    ).toBeNull();
    expect(toTemplateWrite(values, undefined, null).tiebreakers).toBeNull();
    const config = notificationConfig({ enabled: false });
    expect(toTemplateWrite(values, template, config).notifications).toEqual(
      config,
    );
  });

  it('parses a season detail', () => {
    expect(SeasonDetailSchema.parse(seasonDetail()).match_time).toBe(
      '19:00:00',
    );
  });

  it('parses the list envelope with a champion', () => {
    const body = seasonList(
      [seasonListItem({ status: 'completed', champion: teamSlim(4) })],
      true,
    );
    const parsed = SeasonListOutSchema.parse(body);
    expect(parsed.viewer.can_manage).toBe(true);
    expect(parsed.results[0].champion?.name).toBe('Team 4');
  });

  it('parses a team with a private roster, a deleted user and no MMR', () => {
    const [priv, open] = SeasonTeamListSchema.parse([
      seasonTeam(1, { members: null, captain: null }),
      seasonTeam(2, {
        members: [member(null), member(21, { league_mmr: null })],
      }),
    ]);
    expect(priv.members).toBeNull();
    expect(priv.captain).toBeNull();
    expect(open.members?.[0].user).toBeNull();
    expect(open.members?.[1].league_mmr).toBeNull();
  });

  it('parses a bye and a completed match', () => {
    const [bye, done] = SeasonMatchListSchema.parse([
      seasonMatch(1, { team_b: null, status: 'completed' }),
      seasonMatch(2, {
        status: 'completed',
        team_a_wins: 2,
        team_b_wins: 0,
        winner_id: 1,
      }),
    ]);
    expect(bye.team_b).toBeNull();
    expect(done.winner_id).toBe(1);
  });

  it('parses standings', () => {
    const parsed = StandingsOutSchema.parse(standings([standingsRow(1)]));
    expect(parsed.divisions[0].rows[0].tiebreak.buchholz_or_sb).toBe(4.5);
  });

  it('rejects an unknown field on a strict response', () => {
    expect(() =>
      SeasonDetailSchema.parse({ ...seasonDetail(), extra: 1 }),
    ).toThrow();
  });

  it('coerces wire datetimes', () => {
    expect(toDate('2026-12-07T00:00:00Z')?.toISOString()).toBe(
      '2026-12-07T00:00:00.000Z',
    );
    expect(toDate(null)).toBeNull();
    expect(toDate('nope')).toBeNull();
  });
});
