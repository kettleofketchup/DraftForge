import { describe, expect, it } from 'vitest';
import { parseCSV } from './csvParser';

const csvFile = (text: string) =>
  new File([text], 'import.csv', { type: 'text/csv' });

describe('parseCSV', () => {
  it('normalises headers and skips comments and blank lines', async () => {
    const { data, errors } = await parseCSV(
      csvFile(' Steam_Friend_ID ,MMR\n# comment\n\n123,4000\n'),
    );

    expect(errors).toEqual([]);
    expect(data).toEqual([{ steam_friend_id: '123', mmr: '4000' }]);
  });

  it('does not replace row prototypes from a __proto__ header', async () => {
    const { data, errors } = await parseCSV(
      csvFile('__proto__,discord_id\nplain,42\n'),
    );

    expect(errors).toEqual([]);
    expect(data).toHaveLength(1);
    expect(data[0].discord_id).toBe('42');
    expect(Object.getPrototypeOf(data[0])).toBe(Object.prototype);
  });
});
