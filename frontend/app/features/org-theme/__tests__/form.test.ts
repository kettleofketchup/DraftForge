import { describe, expect, it } from 'vitest';

import type { OrgThemeConfig } from '../api.generated';
import {
  AppearanceSchema,
  keepValid,
  normalizeHex,
  toFormValues,
  toUpdate,
} from '../form';

const SAVED: OrgThemeConfig = {
  base: 'aegis',
  primary: '#0f766e',
  accent: null,
  background_tint: '#1e3a5f',
  radius: 'medium',
  heading_font: 'nunito',
};

describe('normalizeHex', () => {
  it.each(['C2410C', ' #C2410C ', '#C2410C', '#c2410c'])('accepts %j', (raw) =>
    expect(normalizeHex(raw)).toBe('#c2410c'),
  );

  it.each(['#c24', 'red', '', '#', '##c2410c', '#c2410c0', '#c2410g'])(
    'refuses %j',
    (raw) => expect(normalizeHex(raw)).toBeNull(),
  );
});

describe('form values', () => {
  it('survive a round trip', () => {
    expect(toUpdate(toFormValues(SAVED))).toEqual(SAVED);
  });

  it('are the site default without a theme', () => {
    expect(toFormValues(null).base).toBe('default');
    expect(toUpdate(toFormValues(null))).toBeNull();
  });

  it('drop every override for the site default', () => {
    expect(toUpdate({ ...toFormValues(SAVED), base: 'default' })).toBeNull();
  });

  it('are sent with normalised colours', () => {
    const update = toUpdate({ ...toFormValues(SAVED), primary: ' C2410C ' });
    expect(update?.primary).toBe('#c2410c');
  });
});

describe('AppearanceSchema', () => {
  it('names the field with an incomplete colour', () => {
    const result = AppearanceSchema.safeParse({
      ...toFormValues(SAVED),
      accent: '#c24',
    });
    expect(result.error?.issues).toMatchObject([
      { path: ['accent'], message: 'Use a colour like #1a2b3c.' },
    ]);
  });

  it('ignores colours the site default hides', () => {
    const values = { ...toFormValues(SAVED), base: 'default', accent: '#c' };
    expect(AppearanceSchema.safeParse(values).success).toBe(true);
  });
});

describe('keepValid', () => {
  it('keeps the last usable colour while one is being typed', () => {
    const before = toFormValues(SAVED);
    expect(
      keepValid({ ...before, primary: '#0f7', radius: 'square' }, before),
    ).toEqual({ ...before, radius: 'square' });
    expect(keepValid({ ...before, primary: null }, before).primary).toBeNull();
    expect(keepValid({ ...before, primary: 'C2410C' }, before).primary).toBe(
      '#c2410c',
    );
  });
});
