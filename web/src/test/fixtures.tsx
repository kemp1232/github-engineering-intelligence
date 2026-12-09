// Test-only helpers: serve the golden snapshot (fixtures/snapshot) through a stubbed fetch.
// Never imported by application code, so none of this reaches the production bundle.
import { render } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { vi } from 'vitest';
import { createQueryClient } from '@/api/queries';
import type {
  DashboardDatasetName, DatasetEnvelope, ManifestResponse, PipelineRunsResponse, RepositoryDetail,
  RepositoryIndexData, RepositoryShard,
} from '@/api/types';
import { AppProviders } from '@/App';
import { AppRoutes } from '@/routes';

const objects = import.meta.glob<unknown>('../../../fixtures/snapshot/gold/objects/*/*.json', { eager: true, import: 'default' });

function objectsOf(dir: string): unknown[] {
  return Object.entries(objects).filter(([path]) => path.includes(`/objects/${dir}/`)).map(([, value]) => value);
}

export function fixtureDataset<T = unknown>(name: DashboardDatasetName | 'repositories'): DatasetEnvelope<T> {
  const [value] = objectsOf(name);
  if (value === undefined) throw new Error(`fixture dataset missing: ${name}`);
  return structuredClone(value) as DatasetEnvelope<T>;
}

export function fixtureRepository(repoId: number): RepositoryDetail | undefined {
  for (const shard of objectsOf('repo_shard') as RepositoryShard[]) {
    const detail = shard.repositories[String(repoId)];
    if (detail !== undefined) return structuredClone(detail);
  }
  return undefined;
}

export const FIXTURE_RUNS: PipelineRunsResponse = {
  runs: [
    { run_id: 'run-2', trigger: 'schedule', status: 'failed', started_at: '2026-12-01T06:00:00Z', finished_at: '2026-12-01T06:03:40Z', stats: { archives_ingested: 2 }, error: 'HTTP 503' },
    { run_id: 'run-1', trigger: 'backfill', status: 'succeeded', started_at: '2026-11-30T18:00:00Z', finished_at: '2026-11-30T18:42:10Z', stats: {}, error: null },
  ],
};

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json; charset=utf-8' } });
}

export function errorBody(code: string, message: string) {
  return { error: { code, message } };
}

/** A fetch stub that answers like the Worker, from the golden snapshot. `overrides` win by pathname. */
export function stubApi(overrides: Record<string, () => Response | Promise<Response>> = {}) {
  const overview = fixtureDataset('overview');
  const manifest: ManifestResponse = {
    version_id: overview.snapshot_version, created_at: overview.generated_at, strategy: 'full_rebuild',
    data_range: overview.data_range, datasets: ['overview', 'contributors', 'pull_requests_issues', 'technology', 'repository_health', 'training', 'pipeline'],
    coverage: overview.coverage, repositories_indexed: 8,
  };
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(typeof input === 'string' ? input : input instanceof URL ? input.href : input.url, 'http://localhost');
    const override = overrides[url.pathname];
    if (override !== undefined) return override();
    if (url.pathname === '/api/manifest') return jsonResponse(manifest);
    if (url.pathname === '/api/health') return jsonResponse({ status: 'ok', snapshot_version: manifest.version_id, checked_at: '2026-12-01T01:00:00Z' });
    if (url.pathname === '/api/pipeline/runs') return jsonResponse(FIXTURE_RUNS);
    const dataset = /^\/api\/datasets\/([a-z_]+)$/.exec(url.pathname)?.[1];
    if (dataset !== undefined) return jsonResponse(fixtureDataset(dataset as DashboardDatasetName));
    if (url.pathname === '/api/repositories') {
      const q = (url.searchParams.get('q') ?? '').toLowerCase();
      const limit = Number(url.searchParams.get('limit') ?? '25');
      const index = fixtureDataset<RepositoryIndexData>('repositories');
      const matches = index.data.items.filter((item) => item.repository.toLowerCase().includes(q));
      return jsonResponse({ items: matches.slice(0, limit), next_cursor: null, total_matches: matches.length, snapshot_version: manifest.version_id });
    }
    const repoId = /^\/api\/repositories\/(\d+)$/.exec(url.pathname)?.[1];
    if (repoId !== undefined) {
      const detail = fixtureRepository(Number(repoId));
      if (detail === undefined) return jsonResponse(errorBody('not_found', 'Repository not in index.'), 404);
      return jsonResponse({ schema_version: 1, snapshot_version: manifest.version_id, generated_at: manifest.created_at,
        data_range: overview.data_range, coverage: overview.coverage, data: detail });
    }
    return jsonResponse(errorBody('not_found', 'Unknown API path.'), 404);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

export function renderWithProviders(ui: ReactNode, path = '/') {
  const client = createQueryClient();
  client.setDefaultOptions({ queries: { retry: false, staleTime: Infinity } });
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AppProviders client={client}>{ui}</AppProviders>
    </MemoryRouter>,
  );
}

export function renderApp(path = '/') {
  return renderWithProviders(<AppRoutes />, path);
}
