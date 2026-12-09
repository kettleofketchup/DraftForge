import { describe, expect, it } from 'vitest';
import { BLOCKER_TEXT, blockerText, permissionLabel } from '../copy';
import type { Blocker } from '../schemas';

const NEW_CODES = [
  'role_above_bot',
  'role_managed_by_integration',
  'role_has_permissions',
  'role_has_overwrites',
  'role_missing',
  'bot_cannot_edit_channel',
  'manage_permissions_requires_overwrite',
  'category_overwrites_exceed_bot',
] as const;

function blocker(overrides: Partial<Blocker>): Blocker {
  return {
    code: 'role_above_bot',
    detail: null,
    role_id: null,
    missing: [],
    role_name: null,
    bot_role_name: null,
    channels: [],
    ...overrides,
  };
}

describe('server management copy', () => {
  it('has text for every new blocker code', () => {
    for (const code of NEW_CODES) {
      expect(BLOCKER_TEXT[code].length).toBeGreaterThan(0);
      expect(blockerText(blocker({ code })).length).toBeGreaterThan(0);
    }
  });

  it('builds the hierarchy instruction from the blocker names', () => {
    expect(
      blockerText(blocker({ role_name: 'DF Staff', bot_role_name: 'Bots' })),
    ).toBe('Drag Bots above DF Staff in Server Settings → Roles.');
  });

  it('names the bits a category override needs', () => {
    expect(
      blockerText(
        blocker({
          code: 'category_overwrites_exceed_bot',
          role_name: 'Casters',
          missing: ['KICK_MEMBERS'],
        }),
      ),
    ).toContain('lacks Kick Members. Remove those bits from the Casters');
  });

  it('labels the voice and management flags', () => {
    expect(permissionLabel('MANAGE_ROLES')).toBe('Manage Roles / Permissions');
    expect(permissionLabel('MOVE_MEMBERS')).toBe('Move Members');
    expect(permissionLabel('category_manage')).toBe(
      'Manage category permissions',
    );
  });
});
