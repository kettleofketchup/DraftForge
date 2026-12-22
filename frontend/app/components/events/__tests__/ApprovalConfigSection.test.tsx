// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { useForm, type UseFormReturn } from 'react-hook-form';
import { describe, expect, it } from 'vitest';
import type { z } from 'zod';

import { GAME_TYPE } from '~/components/game/constants';
import { Form } from '~/components/ui/form';
import { ApprovalConfigSection } from '../ApprovalConfigSection';
import { DISCORD_CONFIG_DEFAULTS, type discordConfigSchema } from '../schemas';

type ApprovalFields = z.input<typeof discordConfigSchema> & {
  game_type: number;
};

let form: UseFormReturn<ApprovalFields>;

function Harness() {
  form = useForm<ApprovalFields>({
    defaultValues: {
      ...DISCORD_CONFIG_DEFAULTS,
      game_type: GAME_TYPE.DOTA2,
      allow_active_mmr: true,
      allow_previous_rank: true,
    },
  });
  return (
    <Form {...form}>
      <ApprovalConfigSection control={form.control} />
    </Form>
  );
}

describe('ApprovalConfigSection rank screenshot', () => {
  it('offers the rank screenshot requirement only under Active MMR', () => {
    render(<Harness />);

    expect(
      screen.getAllByRole('checkbox', { name: /screenshot/i }),
    ).toHaveLength(2);
    expect(
      screen.getByRole('checkbox', { name: /Require MMR screenshot/ }),
    ).toBeTruthy();
    expect(
      screen.queryByRole('checkbox', { name: /Require rank screenshot/ }),
    ).toBeNull();
  });

  it('ticking Require MMR screenshot leaves no other box checked', () => {
    render(<Harness />);

    fireEvent.click(
      screen.getByRole('checkbox', { name: /Require MMR screenshot/ }),
    );

    expect(form.getValues('discord_require_rank_screenshot')).toBe(true);
    const checked = screen
      .getAllByRole('checkbox', { name: /screenshot/i })
      .filter((el) => (el as HTMLInputElement).checked);
    expect(checked).toHaveLength(1);
  });
});

describe('ApprovalConfigSection Steam ID and proof', () => {
  it('binds the Steam ID and proof toggles', () => {
    render(<Harness />);

    fireEvent.click(
      screen.getByTestId('require_steam_id_for_steam_games-toggle'),
    );
    fireEvent.click(
      screen.getByTestId('require_steam_id_when_skill_gated-toggle'),
    );
    expect(form.getValues('require_steam_id_for_steam_games')).toBe(true);
    expect(form.getValues('require_steam_id_when_skill_gated')).toBe(true);
  });

  it('shows the max age only while proof is required', () => {
    render(<Harness />);

    expect(screen.queryByTestId('proof-max-age-days')).toBeNull();
    fireEvent.click(screen.getByTestId('require_validated_proof-toggle'));
    const input = screen.getByTestId('proof-max-age-days') as HTMLInputElement;
    expect(input.value).toBe('30');
    fireEvent.change(input, { target: { value: '14' } });
    expect(form.getValues('require_validated_proof')).toBe(true);
    expect(form.getValues('proof_max_age_days')).toBe(14);
  });
});
