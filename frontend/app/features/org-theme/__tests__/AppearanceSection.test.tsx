// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { StrictMode, type ReactNode } from 'react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { toast } from 'sonner';
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest';

import api from '~/components/api/axios';
import type { SettingsDialogHandle } from '~/components/patterns/SettingsDialog';
import type { SettingsFormUnit } from '~/components/patterns/settingsSaveBar';
import { setOrgThemesAllowed } from '~/theme/cookies';
import { setThemePreview, themePreview } from '~/theme/inputs';
import { useAppliedTheme } from '~/theme/useAppliedTheme';

import { orgThemeKey, orgThemeQueryOptions } from '../api';
import type { OrgThemeConfig } from '../api.generated';
import { useAppearanceSection } from '../useAppearanceSection';

vi.mock('~/components/api/axios', () => ({
  default: { get: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const ORG = 7;
const URL = `/organizations/${ORG}/theme/`;
const SAVED: OrgThemeConfig = {
  base: 'tidal',
  primary: '#0f766e',
  accent: null,
  background_tint: null,
  radius: 'small',
  heading_font: null,
};
const answer = (theme: OrgThemeConfig | null) => ({
  data: { organization_pk: ORG, theme },
});

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
  Element.prototype.scrollIntoView ??= () => undefined;
});

let client: QueryClient;
let unit: SettingsFormUnit;
const selectSection = vi.fn();
const sectionsRef = {
  current: {
    selectSection,
    revealField: vi.fn(),
    sectionOfField: () => undefined,
  } as SettingsDialogHandle<string>,
};

function Section(): ReactNode {
  const section = useAppearanceSection(ORG, true, sectionsRef);
  unit = section.unit;
  return section.content;
}

const base = (id: string) => screen.getByTestId(`appearance-base-${id}`);
const color = (name = 'primary') =>
  screen.getByTestId<HTMLInputElement>(`appearance-${name}`);
const type = (value: string, name?: string) =>
  fireEvent.change(color(name), { target: { value } });
const panel = () => screen.getByTestId('appearance-preview');
const panelVar = (name: string) => panel().style.getPropertyValue(name);
const pagePreview = () => screen.getByTestId('appearance-page-preview');
const save = async () => {
  let ok = false;
  await act(async () => {
    ok = await unit.save();
  });
  return ok;
};

async function open(theme: OrgThemeConfig | null = SAVED) {
  vi.mocked(api.get).mockResolvedValue(answer(theme));
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <StrictMode>
      <QueryClientProvider client={client}>
        <form data-testid="dialog-form">
          <Section />
        </form>
      </QueryClientProvider>
    </StrictMode>,
  );
  await screen.findByTestId('appearance-base-default');
  return view;
}

function choose(name: string, option: string) {
  fireEvent.pointerDown(screen.getByTestId(`appearance-${name}`), {
    button: 0,
    ctrlKey: false,
    pointerType: 'mouse',
  });
  fireEvent.click(screen.getByRole('option', { name: option }));
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.put).mockImplementation(async (_url, theme) =>
    answer(theme as OrgThemeConfig),
  );
  vi.mocked(api.delete).mockResolvedValue(answer(null));
});

afterEach(() => {
  cleanup();
  setThemePreview(undefined);
  setOrgThemesAllowed(true);
});

describe('Appearance section', () => {
  it('hides the overrides for the site default and saves it with DELETE', async () => {
    await open();
    expect(color()).toHaveValue('#0f766e');
    expect(unit.isDirty).toBe(false);

    fireEvent.click(base('default'));
    expect(screen.queryByTestId('appearance-primary')).toBeNull();
    expect(screen.queryByTestId('appearance-radius')).toBeNull();
    await waitFor(() => expect(unit.isDirty).toBe(true));

    expect(await save()).toBe(true);
    expect(api.delete).toHaveBeenCalledWith(URL);
    expect(api.put).not.toHaveBeenCalled();
    expect(client.getQueryData(orgThemeKey(ORG))).toBeNull();
    expect(unit.isDirty).toBe(false);
  });

  it('saves a theme with PUT of the full value', async () => {
    await open(null);
    expect(base('default')).toBeChecked();
    fireEvent.click(base('aegis'));
    type(' C2410C ');
    fireEvent.change(screen.getByTestId('appearance-accent-picker'), {
      target: { value: '#1d4ed8' },
    });
    choose('radius', 'Square');
    choose('heading_font', 'Nunito');

    expect(await save()).toBe(true);
    const theme = {
      base: 'aegis',
      primary: '#c2410c',
      accent: '#1d4ed8',
      background_tint: null,
      radius: 'square',
      heading_font: 'nunito',
    };
    expect(api.put).toHaveBeenCalledWith(URL, theme);
    expect(api.delete).not.toHaveBeenCalled();
    expect(client.getQueryData(orgThemeKey(ORG))).toEqual(theme);
    expect(unit.isDirty).toBe(false);
  });

  it('resets only the form until it is saved', async () => {
    await open();
    fireEvent.click(screen.getByTestId('appearance-reset'));
    expect(base('default')).toBeChecked();
    expect(unit.isDirty).toBe(true);
    expect(api.delete).not.toHaveBeenCalled();

    act(() => unit.discard());
    expect(base('tidal')).toBeChecked();
    expect(color()).toHaveValue('#0f766e');
    expect(unit.isDirty).toBe(false);
  });

  it('returns a colour to the theme with null', async () => {
    await open();
    fireEvent.click(screen.getByTestId('appearance-primary-clear'));
    expect(color()).toHaveValue('');
    expect(panelVar('--primary-fill')).toBe('');
    await save();
    expect(api.put).toHaveBeenCalledWith(URL, { ...SAVED, primary: null });
  });

  it('keeps the last usable colour in the preview while one is typed', async () => {
    await open();
    type('#c2410c');
    expect(panel().dataset.theme).toBe('tidal');
    const fill = panelVar('--primary-fill');
    expect(fill).toBe('rgb(194 65 12)');

    type('#c24');
    expect(
      await screen.findByText('Use a colour like #1a2b3c.'),
    ).toBeInTheDocument();
    expect(panelVar('--primary-fill')).toBe(fill);
    expect(await save()).toBe(false);
    expect(api.put).not.toHaveBeenCalled();
    expect(selectSection).toHaveBeenCalledWith('appearance');

    type('1D4ED8');
    await waitFor(() =>
      expect(screen.queryByText('Use a colour like #1a2b3c.')).toBeNull(),
    );
    fireEvent.blur(color());
    expect(color()).toHaveValue('#1d4ed8');
    expect(panelVar('--primary-fill')).toBe('rgb(29 78 216)');
  });

  it('explains what happened to a colour, and still saves it', async () => {
    await open({ ...SAVED, base: 'slate' });
    const field = () => color().closest<HTMLElement>('[data-field]')!;

    type('#1e1b4b');
    expect(field()).toHaveTextContent(
      'Text and links use a lighter shade so they stay readable.',
    );
    expect(field()).toHaveTextContent(
      'A dark button gets an outline so it stands out.',
    );
    expect(field()).not.toHaveTextContent('Button text switched to black.');

    type('#fbbf24');
    expect(field()).toHaveTextContent('Button text switched to black.');
    expect(field()).toHaveTextContent(
      /This is close to the .*warning.* colours?\. People may mix them up\./,
    );
    expect(await save()).toBe(true);
  });

  it('previews the draft on the page until it is saved or discarded', async () => {
    await open();
    expect(themePreview()).toBeUndefined();
    fireEvent.click(pagePreview());
    expect(themePreview()).toEqual({ theme: SAVED });

    fireEvent.click(base('slate'));
    expect(themePreview()).toEqual({ theme: { ...SAVED, base: 'slate' } });
    fireEvent.click(base('default'));
    expect(themePreview()).toEqual({ theme: null });

    act(() => unit.discard());
    expect(themePreview()).toBeUndefined();
    expect(pagePreview()).not.toBeChecked();

    fireEvent.click(pagePreview());
    fireEvent.click(base('slate'));
    await save();
    expect(themePreview()).toBeUndefined();
    expect(pagePreview()).not.toBeChecked();
  });

  it('keeps the preview until the saved theme is in the cache', async () => {
    await open();
    fireEvent.click(pagePreview());
    type('#c2410c');
    const seen: boolean[] = [];
    client.getQueryCache().subscribe(({ type: event }) => {
      if (event === 'updated') seen.push(themePreview() !== undefined);
    });
    await save();
    expect(seen).toContain(true);
    expect(themePreview()).toBeUndefined();
  });

  it('clears the preview on unmount', async () => {
    const { unmount } = await open();
    fireEvent.click(pagePreview());
    unmount();
    expect(themePreview()).toBeUndefined();
  });

  it('clears the preview, and its switch, on a route change', async () => {
    vi.mocked(api.get).mockResolvedValue(answer(SAVED));
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    function Page() {
      useAppliedTheme(client);
      return <Section />;
    }
    const router = createMemoryRouter([{ path: '*', element: <Page /> }], {
      initialEntries: ['/a'],
    });
    render(
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByTestId('appearance-page-preview'));
    expect(themePreview()).toEqual({ theme: SAVED });
    await act(() => router.navigate('/b'));
    expect(themePreview()).toBeUndefined();
    expect(pagePreview()).not.toBeChecked();
  });

  it('puts the errors of a refused save on their fields', async () => {
    await open();
    type('#c2410c');
    vi.mocked(api.put).mockRejectedValue({
      response: {
        status: 400,
        data: {
          error: 'Some theme settings are not valid.',
          code: 'invalid_theme',
          errors: { radius: 'Choose a corner style from the list.' },
        },
      },
    });
    expect(await save()).toBe(false);
    const field = screen
      .getByTestId('appearance-radius')
      .closest<HTMLElement>('[data-field]')!;
    expect(
      within(field).getByText('Choose a corner style from the list.'),
    ).toBeInTheDocument();
    expect(screen.getByTestId('appearance-error')).toHaveTextContent(
      'Some theme settings are not valid.',
    );
    expect(document.body).not.toHaveTextContent('invalid_theme');
    expect(toast.error).toHaveBeenCalledWith(
      'Some theme settings are not valid.',
    );
    expect(unit.isDirty).toBe(true);
    expect(color()).toHaveValue('#c2410c');

    vi.mocked(api.put).mockResolvedValue(
      answer({ ...SAVED, primary: '#c2410c' }),
    );
    expect(await save()).toBe(true);
    expect(screen.queryByTestId('appearance-error')).toBeNull();
  });

  it('is not undone by a request that began before the save', async () => {
    await open();
    let resolveOld!: (value: unknown) => void;
    vi.mocked(api.get).mockReturnValue(
      new Promise((resolve) => (resolveOld = resolve)),
    );
    const refetch = client
      .refetchQueries({ queryKey: orgThemeKey(ORG) })
      .catch(() => undefined);
    fireEvent.click(base('slate'));
    await save();
    await act(async () => {
      resolveOld(answer(SAVED));
      await refetch;
      await new Promise((resolve) => setTimeout(resolve));
    });
    expect(client.getQueryData(orgThemeKey(ORG))).toEqual({
      ...SAVED,
      base: 'slate',
    });
    expect(base('slate')).toBeChecked();
  });

  it("keeps edits when another admin's theme arrives; discard shows it", async () => {
    await open();
    type('#c2410c');
    const theirs: OrgThemeConfig = { ...SAVED, base: 'aegis', primary: null };
    vi.mocked(api.get).mockResolvedValue(answer(theirs));
    await act(() =>
      client.fetchQuery({ ...orgThemeQueryOptions(ORG), staleTime: 0 }),
    );
    expect(client.getQueryData(orgThemeKey(ORG))).toEqual(theirs);
    expect(color()).toHaveValue('#c2410c');
    expect(base('tidal')).toBeChecked();

    act(() => unit.discard());
    expect(base('aegis')).toBeChecked();
    expect(color()).toHaveValue('');
    expect(unit.isDirty).toBe(false);
  });

  it('says so when this browser has organization themes off', async () => {
    await open();
    expect(screen.queryByTestId('appearance-opted-out')).toBeNull();
    act(() => setOrgThemesAllowed(false));
    expect(screen.getByTestId('appearance-opted-out')).toBeInTheDocument();
  });

  it('nests no form and submits nothing by itself', async () => {
    await open();
    const section = screen.getByTestId('org-settings-appearance');
    expect(section.querySelector('form')).toBeNull();
    const buttons = [...section.querySelectorAll('button')];
    expect(buttons.length).toBeGreaterThan(8);
    expect(buttons.filter((b) => b.type !== 'button')).toEqual([]);
  });
});
