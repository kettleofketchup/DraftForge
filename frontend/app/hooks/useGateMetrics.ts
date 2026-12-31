import { useQuery } from '@tanstack/react-query';
import { getGateMetrics } from '~/components/api/eventsAPI';

export const gateMetricsKey = ['events', 'gate-metrics'] as const;

/** Metrics a roster gate can measure; fixed per deploy. */
export function useGateMetrics(enabled = true) {
  return useQuery({
    queryKey: gateMetricsKey,
    queryFn: getGateMetrics,
    enabled,
    staleTime: Infinity,
  });
}
