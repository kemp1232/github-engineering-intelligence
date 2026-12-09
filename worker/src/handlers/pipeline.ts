import type { PipelineRun, PipelineRunsResponse } from '../contracts';
import { CACHE_NONE, jsonResponse } from '../http';
import { parseLimit, readParams, RUNS_LIMIT } from '../validation';
import type { ApiHandler } from './context';

// The D1 binding cannot be made read-only; the Worker only ever issues this parameterized SELECT.
export const PIPELINE_RUNS_SQL =
  'SELECT run_id, trigger, status, started_at, finished_at, stats, error FROM pipeline_runs '
  + 'ORDER BY started_at DESC, run_id DESC LIMIT ?1';

interface PipelineRunRow {
  run_id: string;
  trigger: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  stats: string | null;
  error: string | null;
}

function parseStats(raw: string | null): Record<string, unknown> {
  if (raw === null) return {};
  try {
    const value: unknown = JSON.parse(raw);
    return typeof value === 'object' && value !== null && !Array.isArray(value) ? value as Record<string, unknown> : {};
  } catch {
    return {};
  }
}

/** GET /api/pipeline/runs?limit=: most recent pipeline runs from D1 (live, not snapshot-backed). */
export const pipelineRuns: ApiHandler = async (ctx) => {
  const params = readParams(ctx.url, ['limit']);
  const limit = parseLimit(params.get('limit'), RUNS_LIMIT);
  const result = await ctx.env.DB.prepare(PIPELINE_RUNS_SQL).bind(limit).all<PipelineRunRow>();
  const runs: PipelineRun[] = result.results.map((row) => ({
    run_id: row.run_id,
    trigger: row.trigger,
    status: row.status,
    started_at: row.started_at,
    finished_at: row.finished_at,
    stats: parseStats(row.stats),
    error: row.error,
  }));
  const body: PipelineRunsResponse = { runs };
  return jsonResponse(body, { cacheControl: CACHE_NONE });
};
