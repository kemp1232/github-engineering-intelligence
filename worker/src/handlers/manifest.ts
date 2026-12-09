import { DASHBOARD_DATASET_NAMES, type ManifestResponse } from '../contracts';
import { cachedJson, snapshotEtag } from '../http';
import type { ApiHandler } from './context';

/** GET /api/manifest: public summary of the current snapshot (no object keys). */
export const manifest: ApiHandler = async (ctx) => {
  const snapshot = await ctx.snapshots.current();
  const { manifest: m } = snapshot;
  return cachedJson(ctx.request, snapshotEtag(snapshot.versionId, 'manifest'), () => {
    const body: ManifestResponse = {
      version_id: snapshot.versionId,
      created_at: m.created_at,
      strategy: m.strategy,
      data_range: m.data_range,
      datasets: DASHBOARD_DATASET_NAMES.filter((name) => m.datasets[name] !== undefined),
      coverage: m.coverage,
      repositories_indexed: m.datasets['repositories']?.row_count ?? 0,
    };
    return body;
  });
};
