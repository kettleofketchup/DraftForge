import type { HeroDraftPresentation } from '../types';

const heroes = [
  {
    id: 1,
    name: 'Synthetic One',
    iconUrl: '/synthetic-one-icon.png',
    portraitUrl: '/synthetic-one-portrait.png',
    groupId: 'test-group',
  },
  {
    id: 9001,
    name: 'Synthetic Other',
    iconUrl: '/synthetic-other-icon.png',
    portraitUrl: '/synthetic-other-portrait.png',
    groupId: 'test-group',
  },
];

const neutralSide = {
  textClassName: 'text-muted-foreground',
  surfaceClassName: 'bg-muted',
  borderClassName: 'border-border',
  ringClassName: 'ring-border',
  pickBorderClassName: 'border-border',
};

export const SYNTHETIC_PRESENTATION: HeroDraftPresentation = {
  catalog: {
    key: 'synthetic-v1',
    heroes,
    groups: [{ id: 'test-group', label: 'Test Group', className: 'bg-muted' }],
    getHero: (id) => heroes.find((hero) => hero.id === id),
    matchesSearch: (id, query) => {
      const hero = heroes.find((candidate) => candidate.id === id);
      return !!hero && hero.name.toLowerCase().includes(query.toLowerCase());
    },
  },
  sides: {
    radiant: { ...neutralSide, label: 'Team A' },
    dire: { ...neutralSide, label: 'Team B' },
  },
  rosterDisplayLimit: 6,
};
