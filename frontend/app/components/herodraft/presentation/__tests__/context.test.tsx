// @vitest-environment jsdom
import {
  cleanup,
  render,
  renderHook,
  screen,
  within,
} from '@testing-library/react';
import { memo } from 'react';
import { afterEach, expect, it } from 'vitest';
import {
  DOTA_PRESENTATION,
  HeroDraftPresentationProvider,
  presentationForConfiguration,
  useHeroDraftPresentation,
} from '..';
import { ACCEPTED_DOTA_CONFIG } from '../../__tests__/supportedDraft';
import { SYNTHETIC_PRESENTATION } from './fixtures';

afterEach(cleanup);

const Probe = memo(function Probe({ label }: { label: string }) {
  const { catalog } = useHeroDraftPresentation();
  const hero = catalog.getHero(1);
  return (
    <div data-testid={label}>
      <span>{hero?.name}</span>
      <img src={hero?.iconUrl ?? undefined} alt="icon" />
      <img src={hero?.portraitUrl ?? undefined} alt="portrait" />
      <span data-testid={`${label}-unknown`}>
        {catalog.getHero(2)?.name ?? 'absent'}
      </span>
    </div>
  );
});

it('requires a provider and isolates supplied presentations', () => {
  expect(() => renderHook(() => useHeroDraftPresentation())).toThrow(
    'Hero draft presentation requires supported content',
  );

  const changedHero = {
    ...SYNTHETIC_PRESENTATION.catalog.heroes[0],
    name: 'Updated One',
    iconUrl: '/updated-icon.png',
    portraitUrl: '/updated-portrait.png',
  };
  const updated = {
    ...SYNTHETIC_PRESENTATION,
    catalog: {
      ...SYNTHETIC_PRESENTATION.catalog,
      heroes: [changedHero, SYNTHETIC_PRESENTATION.catalog.heroes[1]],
      getHero: (id: number) =>
        id === 1 ? changedHero : SYNTHETIC_PRESENTATION.catalog.getHero(id),
    },
  };
  const tree = (value: typeof SYNTHETIC_PRESENTATION) => (
    <>
      <HeroDraftPresentationProvider value={DOTA_PRESENTATION}>
        <Probe label="dota" />
      </HeroDraftPresentationProvider>
      <HeroDraftPresentationProvider value={value}>
        <Probe label="synthetic" />
      </HeroDraftPresentationProvider>
    </>
  );
  const { rerender } = render(tree(SYNTHETIC_PRESENTATION));
  const dota = within(screen.getByTestId('dota'));
  const synthetic = within(screen.getByTestId('synthetic'));
  expect(dota.getByText('Anti-Mage')).toBeTruthy();
  expect(dota.getByAltText('icon').getAttribute('src')).toBe(
    DOTA_PRESENTATION.catalog.getHero(1)?.iconUrl,
  );
  expect(dota.getByAltText('portrait').getAttribute('src')).toBe(
    DOTA_PRESENTATION.catalog.getHero(1)?.portraitUrl,
  );
  expect(synthetic.getByText('Synthetic One')).toBeTruthy();
  expect(synthetic.getByAltText('icon').getAttribute('src')).toBe(
    '/synthetic-one-icon.png',
  );
  expect(synthetic.getByAltText('portrait').getAttribute('src')).toBe(
    '/synthetic-one-portrait.png',
  );
  expect(screen.getByTestId('synthetic-unknown').textContent).toBe('absent');

  rerender(tree(updated));
  expect(synthetic.getByText('Updated One')).toBeTruthy();
  expect(synthetic.queryByText('Synthetic One')).toBeNull();
  expect(synthetic.getByAltText('icon').getAttribute('src')).toBe(
    '/updated-icon.png',
  );
  expect(synthetic.getByAltText('portrait').getAttribute('src')).toBe(
    '/updated-portrait.png',
  );
  expect(dota.getByText('Anti-Mage')).toBeTruthy();
  expect(dota.getByAltText('icon').getAttribute('src')).toBe(
    DOTA_PRESENTATION.catalog.getHero(1)?.iconUrl,
  );
});

it('limits the Dota grid to the accepted eligible pool without hiding history lookups', () => {
  const scoped = presentationForConfiguration({
    ...ACCEPTED_DOTA_CONFIG,
    eligible_hero_ids: [2, 1],
  });
  expect(scoped?.catalog.heroes.map((hero) => hero.id)).toEqual([1, 2]);
  expect(scoped?.catalog.getHero(3)?.name).toBe(
    DOTA_PRESENTATION.catalog.getHero(3)?.name,
  );
  expect(
    presentationForConfiguration({ ...ACCEPTED_DOTA_CONFIG, game_type: 2 }),
  ).toBeNull();
});
