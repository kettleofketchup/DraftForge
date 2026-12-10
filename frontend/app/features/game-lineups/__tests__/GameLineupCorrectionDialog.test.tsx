// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { GameLineupCorrectionDialog } from '../GameLineupCorrectionDialog';
import { gameLineupKeys } from '../queries';
import {
  GAME,
  TOURNAMENT,
  historyPage,
  liveNorth,
  liveSouth,
  revId,
  revision,
} from './fixtures';

const axiosMock = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('~/components/api/axios', () => ({
  default: axiosMock,
  api: axiosMock,
}));

function renderDialog(
  onCorrected = vi.fn(),
  seed?: (client: QueryClient) => void,
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
  });
  seed?.(client);
  const invalidate = vi.spyOn(client, 'invalidateQueries');
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  render(
    <GameLineupCorrectionDialog
      open
      onOpenChange={vi.fn()}
      gameId={GAME}
      tournamentId={TOURNAMENT}
      teams={[liveNorth, liveSouth]}
      radiantTeamId={1}
      direTeamId={2}
      onCorrected={onCorrected}
    />,
    { wrapper: Wrapper },
  );
  return { invalidate };
}

const submit = () => screen.getByTestId('lineup-correction-submit');

let activeVersion = 2;

function fillValid() {
  fireEvent.change(screen.getByTestId('lineup-correction-reason'), {
    target: { value: 'Stand-in played for North' },
  });
  fireEvent.click(screen.getByTestId('lineup-correction-confirm'));
}

beforeEach(() => {
  axiosMock.post.mockReset();
  activeVersion = 2;
  axiosMock.get.mockReset();
  axiosMock.get.mockImplementation(async () => ({
    data: historyPage([revision(activeVersion)], {
      active_revision_id: revId(activeVersion),
      active_version: activeVersion,
    }),
  }));
});

describe('GameLineupCorrectionDialog', () => {
  it('requires a nonblank reason and confirmation', async () => {
    renderDialog();
    expect(submit()).toBeDisabled();
    await waitFor(() => expect(axiosMock.get).toHaveBeenCalled());
    fireEvent.change(screen.getByTestId('lineup-correction-reason'), {
      target: { value: '   ' },
    });
    fireEvent.click(screen.getByTestId('lineup-correction-confirm'));
    expect(submit()).toBeDisabled();
    fireEvent.change(screen.getByTestId('lineup-correction-reason'), {
      target: { value: 'Stand-in played' },
    });
    await waitFor(() => expect(submit()).toBeEnabled());
  });

  it('posts the expected version and team ids, never state ids', async () => {
    const onCorrected = vi.fn();
    axiosMock.post.mockResolvedValue({
      data: { lineup: revision(3), game: undefined },
    });
    renderDialog(onCorrected);
    fillValid();
    await waitFor(() => expect(submit()).toBeEnabled());
    fireEvent.click(submit());
    await waitFor(() => expect(onCorrected).toHaveBeenCalled());
    expect(axiosMock.post).toHaveBeenCalledWith(
      `/game/${GAME}/lineup/correct/`,
      {
        expected_version: 2,
        reason: 'Stand-in played for North',
        radiant_team_id: 1,
        dire_team_id: 2,
      },
    );
  });

  it('disables submit while the correction is pending', async () => {
    axiosMock.post.mockReturnValue(new Promise(() => {}));
    renderDialog();
    fillValid();
    await waitFor(() => expect(submit()).toBeEnabled());
    fireEvent.click(submit());
    await waitFor(() => expect(submit()).toBeDisabled());
  });

  it('reloads the current version on a stale conflict without retrying', async () => {
    axiosMock.post.mockRejectedValue(
      Object.assign(new Error('conflict'), {
        isAxiosError: true,
        response: {
          status: 409,
          data: { error: 'stale', code: 'stale_lineup_version' },
        },
      }),
    );
    const onCorrected = vi.fn();
    const { invalidate } = renderDialog(onCorrected);
    fillValid();
    await waitFor(() => expect(submit()).toBeEnabled());
    fireEvent.click(submit());
    expect(
      await screen.findByTestId('lineup-correction-error'),
    ).toHaveTextContent(/changed since you opened it/);
    expect(axiosMock.post).toHaveBeenCalledTimes(1);
    expect(onCorrected).not.toHaveBeenCalled();
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: ['bracket', TOURNAMENT],
    });
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: gameLineupKeys.game(GAME),
    });
  });

  it('shows the server message for other rejections', async () => {
    axiosMock.post.mockRejectedValue(
      Object.assign(new Error('bad'), {
        isAxiosError: true,
        response: {
          status: 400,
          data: {
            error: 'Clear this game result before changing its teams.',
            code: 'lineup_result_must_be_unset',
          },
        },
      }),
    );
    renderDialog();
    fillValid();
    await waitFor(() => expect(submit()).toBeEnabled());
    fireEvent.click(submit());
    expect(
      await screen.findByTestId('lineup-correction-error'),
    ).toHaveTextContent('Clear this game result');
  });

  it('resubmits a conflicted correction with the reloaded version', async () => {
    const conflict = Object.assign(new Error('conflict'), {
      isAxiosError: true,
      response: {
        status: 409,
        data: { error: 'stale', code: 'stale_lineup_version' },
      },
    });
    axiosMock.post.mockRejectedValueOnce(conflict).mockResolvedValueOnce({
      data: { lineup: revision(4), game: undefined },
    });
    renderDialog();
    fillValid();
    await waitFor(() => expect(submit()).toBeEnabled());
    activeVersion = 3;
    fireEvent.click(submit());
    await screen.findByTestId('lineup-correction-error');
    await waitFor(() => expect(submit()).toBeEnabled());
    fireEvent.click(submit());
    await waitFor(() => expect(axiosMock.post).toHaveBeenCalledTimes(2));
    expect(axiosMock.post.mock.calls[0][1]).toMatchObject({
      expected_version: 2,
    });
    expect(axiosMock.post.mock.calls[1][1]).toMatchObject({
      expected_version: 3,
    });
  });

  it('refetches the expected version over a fresh cached page', async () => {
    axiosMock.post.mockResolvedValue({
      data: { lineup: revision(3), game: undefined },
    });
    renderDialog(vi.fn(), (client) =>
      client.setQueryData(
        gameLineupKeys.history(GAME, null),
        historyPage([revision(1)], {
          active_revision_id: revId(1),
          active_version: 1,
        }),
      ),
    );
    fillValid();
    await waitFor(() => expect(submit()).toBeEnabled());
    expect(axiosMock.get).toHaveBeenCalled();
    fireEvent.click(submit());
    await waitFor(() => expect(axiosMock.post).toHaveBeenCalled());
    expect(axiosMock.post.mock.calls[0][1]).toMatchObject({
      expected_version: 2,
    });
  });

  it('stays disabled when the lineup history is missing', async () => {
    axiosMock.get.mockRejectedValue(
      Object.assign(new Error('missing'), {
        isAxiosError: true,
        response: { status: 404, data: {} },
      }),
    );
    renderDialog();
    fillValid();
    await waitFor(() => expect(axiosMock.get).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(submit()).toBeDisabled();
  });
});
