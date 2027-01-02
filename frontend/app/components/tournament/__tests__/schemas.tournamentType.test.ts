import { describe, expect, it } from 'vitest';
import {
  BRACKET_TYPE_VALUES,
  CreateTournamentSchema,
  TournamentSchema,
} from '../schemas';

describe('tournament type schemas', () => {
  it.each([
    ['TournamentSchema', TournamentSchema.shape.tournament_type],
    ['CreateTournamentSchema', CreateTournamentSchema.shape.tournament_type],
  ])('%s accepts inhouse and rejects unknown types', (_name, schema) => {
    expect(schema.safeParse('inhouse').success).toBe(true);
    expect(schema.safeParse('nope').success).toBe(false);
  });

  it('keeps inhouse out of the bracket types', () => {
    expect(BRACKET_TYPE_VALUES).toEqual([
      'single_elimination',
      'double_elimination',
      'swiss',
    ]);
  });
});
