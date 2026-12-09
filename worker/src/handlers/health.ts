import type { HealthResponse } from '../contracts';
import { CACHE_NONE, HttpError, jsonResponse } from '../http';
import { isoNow, type ApiHandler } from './context';

/** GET /api/health: 200 with status 'ok' when the current snapshot resolves, else 'degraded'. */
export const health: ApiHandler = async (ctx) => {
  let snapshotVersion: string | null = null;
  try {
    snapshotVersion = (await ctx.snapshots.current()).versionId;
  } catch (error) {
    if (!(error instanceof HttpError)) throw error;
  }
  const body: HealthResponse = {
    status: snapshotVersion === null ? 'degraded' : 'ok',
    snapshot_version: snapshotVersion,
    checked_at: isoNow(ctx.now),
  };
  return jsonResponse(body, { cacheControl: CACHE_NONE });
};
