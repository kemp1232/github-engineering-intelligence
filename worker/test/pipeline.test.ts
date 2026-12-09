import { beforeEach, describe, expect, it } from 'vitest';
import type { PipelineRunsResponse } from '../src/contracts';
import { PIPELINE_RUNS_SQL } from '../src/handlers/pipeline';
import { createHarness, expectError, type Harness } from './fakes/harness';

function run(index: number): Record<string, unknown> {
  const day = String(10 - index).padStart(2, '0');
  return {
    run_id: `run-${index}`,
    trigger: 'schedule',
    status: index === 1 ? 'failed' : 'succeeded',
    started_at: `2026-12-${day}T00:00:00Z`,
    finished_at: index === 0 ? null : `2026-12-${day}T00:10:00Z`,
    stats: index === 2 ? 'not json' : JSON.stringify({ archives: index }),
    error: index === 1 ? 'budget exceeded' : null,
  };
}

describe('GET /api/pipeline/runs', () => {
  let h: Harness;

  beforeEach(async () => {
    h = await createHarness();
    h.db.rows = Array.from({ length: 60 }, (_, i) => run(i));
  });

  it('limit_bounds', async () => {
    const byDefault = (await (await h.fetch('/api/pipeline/runs')).json()) as PipelineRunsResponse;
    expect(byDefault.runs).toHaveLength(20);
    const max = (await (await h.fetch('/api/pipeline/runs?limit=50')).json()) as PipelineRunsResponse;
    expect(max.runs).toHaveLength(50);
    expect(h.db.queries.map((query) => query.params)).toEqual([[20], [50]]);
    for (const limit of ['0', '51', 'x', '', '2.5']) {
      await expectError(await h.fetch(`/api/pipeline/runs?limit=${limit}`), 400, 'invalid_parameter');
    }
    await expectError(await h.fetch('/api/pipeline/runs?status=failed'), 400, 'invalid_parameter');
    expect(h.db.queries).toHaveLength(2);
  });

  it('maps_rows_to_contract', async () => {
    const response = await h.fetch('/api/pipeline/runs?limit=3');
    expect(response.status).toBe(200);
    expect(response.headers.get('Cache-Control')).toBe('private, no-store');
    const body = (await response.json()) as PipelineRunsResponse;
    expect(body.runs[0]).toEqual({
      run_id: 'run-0', trigger: 'schedule', status: 'succeeded', started_at: '2026-12-10T00:00:00Z',
      finished_at: null, stats: { archives: 0 }, error: null,
    });
    expect(body.runs[1]?.error).toBe('budget exceeded');
    expect(body.runs[2]?.stats).toEqual({});
  });

  it('parameterized_select_only', async () => {
    await h.fetch('/api/pipeline/runs?limit=7');
    expect(h.db.queries).toEqual([{ sql: PIPELINE_RUNS_SQL, params: [7], method: 'all' }]);
    expect(PIPELINE_RUNS_SQL).toMatch(/^SELECT /);
    expect(PIPELINE_RUNS_SQL).not.toMatch(/\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|PRAGMA)\b/i);
    expect(PIPELINE_RUNS_SQL).toContain('?1');
  });

  it('d1_error_500_consistent', async () => {
    h.db.error = new Error('D1_ERROR: no such table: pipeline_runs (secret detail)');
    const response = await h.fetch('/api/pipeline/runs');
    expect(response.status).toBe(500);
    const text = await response.text();
    expect(text).not.toContain('secret detail');
    expect(JSON.parse(text)).toEqual({ error: { code: 'internal', message: 'Internal error.' } });
    expect(response.headers.get('X-Content-Type-Options')).toBe('nosniff');
  });
});
