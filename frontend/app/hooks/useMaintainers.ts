'use client';
import { useQuery } from '@tanstack/react-query';
import { fetchMaintainers } from '~/components/api/userAPI';

export const MAINTAINERS_QUERY_KEY = ['users', 'maintainers'] as const;

/** Site maintainers from `GET /api/users/maintainers/` (public row shape). */
export function useMaintainers() {
  return useQuery({
    queryKey: MAINTAINERS_QUERY_KEY,
    queryFn: fetchMaintainers,
    staleTime: 60 * 60 * 1000,
  });
}
