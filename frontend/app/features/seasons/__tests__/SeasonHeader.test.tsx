// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it } from 'vitest';
import { SeasonHeader } from '../components/SeasonHeader';
import { seasonPermissions } from '../permissions';
import { seasonDetail } from './fixtures';

afterEach(cleanup);

describe('SeasonHeader', () => {
  it('renders the organization › league › season breadcrumb', () => {
    render(
      <MemoryRouter>
        <SeasonHeader
          season={seasonDetail()}
          league={{
            pk: 3,
            name: 'Weekend League',
            organization: { pk: 2, name: 'Dota Org' },
          }}
        />
      </MemoryRouter>,
    );
    const crumbs = screen.getByRole('navigation');
    expect(crumbs).toHaveTextContent('Dota Org');
    expect(crumbs).toHaveTextContent('Weekend League');
    expect(crumbs).toHaveTextContent('Season');
    expect(
      screen.getByRole('link', { name: 'Weekend League' }),
    ).toHaveAttribute('href', '/leagues/3/seasons');
    expect(screen.getByTestId('season-status')).toHaveTextContent(
      'Regular season',
    );
    expect(screen.getByTestId('season-header')).toHaveTextContent(
      'Swiss 5 rounds, Bo2',
    );
    expect(screen.getByTestId('season-header')).toHaveTextContent(
      'Sun 19:00 (America/New_York)',
    );
  });
  it('renders the lifecycle pill with the brand tone', () => {
    render(
      <MemoryRouter>
        <SeasonHeader
          season={seasonDetail({ status: 'regular_season' })}
          league={{
            pk: 3,
            name: 'Weekend League',
            organization: { pk: 2, name: 'Dota Org' },
          }}
        />
      </MemoryRouter>,
    );
    const pill = screen.getByTestId('season-status');
    expect(pill).toHaveTextContent('Regular season');
    expect(pill).toHaveClass('text-primary');
  });
});

describe('seasonPermissions', () => {
  it('reads the viewer block', () => {
    const viewer = {
      ...seasonDetail().viewer,
      can_manage: true,
      is_captain: true,
      roster_locked: false,
    };
    expect(seasonPermissions(seasonDetail({ viewer }))).toEqual({
      canManage: true,
      canStaff: false,
      isCaptain: true,
      canRegister: false,
      rosterLocked: false,
    });
  });

  it('denies everything without a season', () => {
    expect(seasonPermissions(null).canManage).toBe(false);
    expect(seasonPermissions(null).rosterLocked).toBe(true);
  });
});
