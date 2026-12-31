import { describe, expect, it } from 'vitest';

import {
  OrgThemeConfigSchema,
  OrgThemeResponseSchema,
  OrgThemeUpdateSchema,
} from '../../app/features/org-theme/api.generated';
import { THEMES, type ThemeDef } from '../../app/theme/registry';

const theme = {
  base: 'aegis',
  primary: '#c2410c',
  accent: null,
  background_tint: null,
  radius: 'small',
  heading_font: null,
};

describe('organization theme schemas', () => {
  it('offers every registered theme an organization may pick', () => {
    const selectable = (THEMES as readonly ThemeDef[])
      .filter(({ orgSelectable }) => orgSelectable !== false)
      .map(({ id }) => id);
    expect([...OrgThemeUpdateSchema.shape.base.options].sort()).toEqual(
      selectable.sort(),
    );
    expect(OrgThemeConfigSchema.shape.base.options).toEqual(
      OrgThemeUpdateSchema.shape.base.options,
    );
  });

  it.each(['#c2410c\n', '#abc', 'red', '#c2410c;}'])(
    'rejects the colour %j',
    (primary) => {
      expect(
        OrgThemeUpdateSchema.safeParse({ ...theme, primary }).success,
      ).toBe(false);
      expect(
        OrgThemeConfigSchema.safeParse({ ...theme, primary }).success,
      ).toBe(false);
    },
  );

  it('is strict for updates and lenient for responses', () => {
    const newer = { ...theme, from_the_future: 1 };
    expect(OrgThemeUpdateSchema.safeParse(newer).success).toBe(false);
    expect(
      OrgThemeResponseSchema.parse({ organization_pk: 12, theme: newer }),
    ).toEqual({ organization_pk: 12, theme });
    expect(
      OrgThemeResponseSchema.parse({ organization_pk: 12, theme: null }).theme,
    ).toBeNull();
  });
});
