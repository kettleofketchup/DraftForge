// @vitest-environment jsdom
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderToString } from 'react-dom/server';
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest';

import { PortalContainerContext } from '~/components/ui/portal-container';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '~/components/ui/select';
import { TooltipProvider } from '~/components/ui/tooltip';
import {
  ORG_THEMES_COOKIE,
  ORG_THEMES_OFF,
  readViewerTheme,
  setOrgThemesAllowed,
  setViewerTheme,
  THEME_COOKIE,
} from '~/theme/cookies';
import { DEFAULT_THEME_ID, themeDef, THEMES } from '~/theme/registry';
import { ThemesPage, ThemeSpecimen } from '..';

const DEFAULT = themeDef(DEFAULT_THEME_ID);
const OTHER = THEMES.find(({ id }) => id !== DEFAULT_THEME_ID)!;

const page = (
  <TooltipProvider>
    <ThemesPage />
  </TooltipProvider>
);

const tile = (id: string) => screen.getByTestId(`theme-tile-${id}`);
const useButton = (id: string) => screen.getByTestId(`theme-use-${id}`);
const siteDefault = () =>
  screen.getByRole('button', { name: 'Use site default' });
const orgThemes = () =>
  screen.getByRole('switch', {
    name: 'Show organization themes on their pages',
  });

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
  Element.prototype.scrollIntoView ??= () => {};
  Element.prototype.hasPointerCapture ??= () => false;
});
beforeEach(() => {
  setViewerTheme(null);
  setOrgThemesAllowed(true);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('ThemesPage', () => {
  it('shows one tile per theme, none pressed before a choice', () => {
    render(page);
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(
      'Themes',
    );
    expect(
      screen.getByText('Pick how DraftForge looks in this browser.'),
    ).toBeVisible();
    for (const { id, name } of THEMES) {
      expect(tile(id)).toHaveAttribute('data-theme', id);
      const use = within(tile(id)).getByRole('button', { name: `Use ${name}` });
      expect(use).toHaveAttribute('aria-pressed', 'false');
    }
    expect(siteDefault()).toHaveAttribute('aria-pressed', 'true');
  });

  it('writes the cookie and marks the chosen theme in use', async () => {
    render(page);
    await userEvent.click(useButton(OTHER.id));
    expect(readViewerTheme(document.cookie)).toBe(OTHER.id);
    expect(useButton(OTHER.id)).toHaveAttribute('aria-pressed', 'true');
    expect(useButton(OTHER.id)).toHaveAccessibleName(`In use: ${OTHER.name}`);
    expect(useButton(OTHER.id)).toHaveFocus();
    expect(useButton(DEFAULT.id)).toHaveAttribute('aria-pressed', 'false');
    expect(siteDefault()).toHaveAttribute('aria-pressed', 'false');
  });

  it('treats picking the default theme as a choice, not as the site default', async () => {
    render(page);
    await userEvent.click(useButton(DEFAULT.id));
    expect(readViewerTheme(document.cookie)).toBe(DEFAULT.id);
    expect(useButton(DEFAULT.id)).toHaveAttribute('aria-pressed', 'true');
    expect(siteDefault()).toHaveAttribute('aria-pressed', 'false');
  });

  it('deletes the cookie with "Use site default"', async () => {
    setViewerTheme(OTHER.id);
    render(page);
    await userEvent.click(siteDefault());
    expect(document.cookie).not.toContain(THEME_COOKIE);
    expect(useButton(OTHER.id)).toHaveAttribute('aria-pressed', 'false');
    expect(siteDefault()).toHaveAttribute('aria-pressed', 'true');
  });

  it('turns organization themes off and on', async () => {
    render(page);
    const toggle = orgThemes();
    expect(toggle).toBeChecked();
    await userEvent.click(toggle);
    expect(toggle).not.toBeChecked();
    expect(document.cookie).toContain(`${ORG_THEMES_COOKIE}=${ORG_THEMES_OFF}`);
    await userEvent.click(toggle);
    expect(toggle).toBeChecked();
    expect(document.cookie).not.toContain(ORG_THEMES_COOKIE);
  });

  it('starts the organization switch from the cookie', () => {
    setOrgThemesAllowed(false);
    render(page);
    expect(orgThemes()).not.toBeChecked();
  });

  it('claims no choice in server HTML', () => {
    setViewerTheme(OTHER.id);
    const html = renderToString(page);
    expect(html).not.toContain('aria-pressed="true"');
    expect(html).not.toContain('In use');
    expect(html).not.toContain('Show toast');
  });

  it('offers a toast only while the compared theme is in use', async () => {
    render(page);
    expect(screen.getByRole('button', { name: 'Show toast' })).toBeVisible();
    await userEvent.click(screen.getByRole('tab', { name: OTHER.name }));
    expect(screen.queryByRole('button', { name: 'Show toast' })).toBeNull();
    await userEvent.click(useButton(OTHER.id));
    expect(screen.getByRole('button', { name: 'Show toast' })).toBeVisible();
  });

  it('makes no requests', () => {
    const fetched = vi.spyOn(globalThis, 'fetch');
    const xhr = vi.spyOn(XMLHttpRequest.prototype, 'send');
    render(page);
    expect(fetched).not.toHaveBeenCalled();
    expect(xhr).not.toHaveBeenCalled();
    const remote = [...document.querySelectorAll('img')].filter(
      ({ src }) => !src.startsWith('data:'),
    );
    expect(remote).toEqual([]);
  });

  it('shows long and Cyrillic names in the specimen', () => {
    render(page);
    expect(
      screen.getAllByText('Верховный Главнокомандующий Обороны').length,
    ).toBeGreaterThan(0);
    expect(
      screen.getAllByText('Extraordinarily Long Championship Team Name').length,
    ).toBeGreaterThan(0);
  });
});

function OpenSelect() {
  return (
    <Select open>
      <SelectTrigger>
        <SelectValue placeholder="Side" />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="a">Option A</SelectItem>
      </SelectContent>
    </Select>
  );
}

describe('portal container', () => {
  it('opens a select inside the specimen it belongs to', async () => {
    render(
      <TooltipProvider>
        <ThemeSpecimen theme={OTHER.id} />
      </TooltipProvider>,
    );
    const specimen = screen.getByTestId(`theme-specimen-${OTHER.id}`);
    within(specimen).getByRole('combobox', { name: 'Side' }).focus();
    await userEvent.keyboard('{Enter}');
    expect(specimen).toContainElement(await screen.findByRole('listbox'));
  });

  it('passes the variables of a derived theme to the specimen', () => {
    render(
      <TooltipProvider>
        <ThemeSpecimen theme={OTHER.id} vars={{ '--primary': 'red' }} compact />
      </TooltipProvider>,
    );
    const specimen = screen.getByTestId(`theme-specimen-${OTHER.id}`);
    expect(specimen.style.getPropertyValue('--primary')).toBe('red');
    expect(specimen).toHaveClass('dark');
  });

  it('opens a select in the body without a provider', () => {
    const { container } = render(<OpenSelect />);
    const list = screen.getByRole('listbox');
    expect(container).not.toContainElement(list);
    expect(document.body).toContainElement(list);
  });

  it('opens a select in the provided element', () => {
    const host = document.body.appendChild(document.createElement('div'));
    render(
      <PortalContainerContext value={host}>
        <OpenSelect />
      </PortalContainerContext>,
    );
    expect(host).toContainElement(screen.getByRole('listbox'));
    host.remove();
  });
});
