import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  assertCurrentDraftResponse,
  createHeroDraft,
  getHeroDraft,
  resetDraft,
  setReady,
  submitChoice,
  submitPick,
  triggerRoll,
  type CreateHeroDraftOptions,
  type DraftTarget,
} from '~/components/herodraft/api';
import type { DraftDispatchToken } from '~/components/herodraft/configuration/tokens';
import { getLogger } from '~/lib/logger';

const log = getLogger('useHeroDraft');

export function useHeroDraft(
  draftId: number | null,
  options?: { retry?: boolean; refetchOnWindowFocus?: boolean },
) {
  return useQuery({
    queryKey: ['herodraft', draftId],
    queryFn: () => {
      if (!draftId) throw new Error('No draft ID');
      return getHeroDraft(draftId);
    },
    enabled: !!draftId,
    ...options,
  });
}

export function useCreateHeroDraft() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      gameId,
      options,
    }: {
      gameId: number;
      options?: CreateHeroDraftOptions;
    }) => createHeroDraft(gameId, options),
    onSuccess: (data) => {
      queryClient.setQueryData(['herodraft', data.id], data);
      log.debug('Created hero draft', data.id);
    },
  });
}

export function useSetReady() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: setReady,
    onSuccess: (data) => {
      assertCurrentDraftResponse(data);
      queryClient.setQueryData(['herodraft', data.id], data);
    },
  });
}

export function useTriggerRoll() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: triggerRoll,
    onSuccess: (data) => {
      assertCurrentDraftResponse(data);
      queryClient.setQueryData(['herodraft', data.id], data);
    },
  });
}

export function useSubmitChoice() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      token,
      choiceType,
      value,
    }: {
      token: DraftDispatchToken;
      choiceType: 'pick_order' | 'side';
      value: 'first' | 'second' | 'radiant' | 'dire';
    }) => submitChoice(token, choiceType, value),
    onSuccess: (data) => {
      assertCurrentDraftResponse(data);
      queryClient.setQueryData(['herodraft', data.id], data);
    },
  });
}

export function useSubmitPick() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      token,
      heroId,
    }: {
      token: DraftDispatchToken;
      heroId: number;
    }) => submitPick(token, heroId),
    onSuccess: (data) => {
      assertCurrentDraftResponse(data);
      queryClient.setQueryData(['herodraft', data.id], data);
    },
  });
}

export function useResetHeroDraft() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (target: DraftTarget) => resetDraft(target),
    onSuccess: (data) => {
      assertCurrentDraftResponse(data);
      queryClient.setQueryData(['herodraft', data.id], data);
      log.debug('Reset hero draft', data.id);
    },
  });
}
