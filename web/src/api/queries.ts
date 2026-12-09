import { keepPreviousData, QueryClient, useQuery } from '@tanstack/react-query';
import { ApiClientError, apiGet } from './client';
import type {
  DashboardDatasetName, DashboardDatasetResponse, HealthResponse, ManifestResponse, PipelineRunsResponse,
  RepositoryDetailResponse, RepositorySearchResponse,
} from './types';

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        // Snapshot responses are revalidated by ETag after 60 s (Worker Cache-Control).
        staleTime: 60_000,
        refetchOnWindowFocus: false,
        retry: (failureCount, error) => error instanceof ApiClientError && error.retryable && failureCount < 2,
      },
    },
  });
}

export const queryKeys = {
  manifest: ['manifest'] as const,
  health: ['health'] as const,
  dataset: (name: DashboardDatasetName) => ['dataset', name] as const,
  search: (q: string, limit: number) => ['repositories', 'search', q, limit] as const,
  repository: (id: number) => ['repositories', 'detail', id] as const,
  runs: (limit: number) => ['pipeline', 'runs', limit] as const,
};

export function useManifest() {
  return useQuery({
    queryKey: queryKeys.manifest,
    queryFn: ({ signal }) => apiGet<ManifestResponse>('/api/manifest', signal),
  });
}

export function useHealth() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: ({ signal }) => apiGet<HealthResponse>('/api/health', signal),
    staleTime: 30_000,
  });
}

export function useDataset<N extends DashboardDatasetName>(name: N) {
  return useQuery({
    queryKey: queryKeys.dataset(name),
    queryFn: ({ signal }) => apiGet<DashboardDatasetResponse<N>>(`/api/datasets/${name}`, signal),
  });
}

export const SEARCH_MAX_QUERY = 100;

export function useRepositorySearch(q: string, limit = 10) {
  const query = q.trim().slice(0, SEARCH_MAX_QUERY);
  return useQuery({
    queryKey: queryKeys.search(query, limit),
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({ q: query, limit: String(limit) });
      return apiGet<RepositorySearchResponse>(`/api/repositories?${params.toString()}`, signal);
    },
    enabled: query.length > 0,
    placeholderData: keepPreviousData,
  });
}

/** Repository ids are validated like the Worker does before any request is made. */
export function parseRepoId(raw: string | undefined): number | null {
  if (raw === undefined || !/^[1-9]\d{0,15}$/.test(raw)) return null;
  const value = Number(raw);
  return Number.isSafeInteger(value) ? value : null;
}

export function useRepository(id: number | null) {
  return useQuery({
    queryKey: queryKeys.repository(id ?? 0),
    queryFn: ({ signal }) => apiGet<RepositoryDetailResponse>(`/api/repositories/${String(id)}`, signal),
    enabled: id !== null,
  });
}

export function usePipelineRuns(limit = 20) {
  return useQuery({
    queryKey: queryKeys.runs(limit),
    queryFn: ({ signal }) => apiGet<PipelineRunsResponse>(`/api/pipeline/runs?limit=${String(limit)}`, signal),
    staleTime: 30_000,
  });
}
