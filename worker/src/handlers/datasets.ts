import { CACHE_SNAPSHOT, HttpError, ifNoneMatchHits, jsonResponse, notModified, snapshotEtag } from '../http';
import { parseDatasetName, readParams } from '../validation';
import type { ApiHandler } from './context';

/** GET /api/datasets/:name: the stored dashboard envelope of the current snapshot. */
export const dataset: ApiHandler = async (ctx, params) => {
  readParams(ctx.url, []);
  const name = parseDatasetName(params['name'] ?? '');
  const snapshot = await ctx.snapshots.current();
  if (snapshot.manifest.datasets[name] === undefined) {
    throw new HttpError('snapshot_unavailable', `Dataset '${name}' is not in the current snapshot.`);
  }
  const etag = snapshotEtag(snapshot.versionId, name);
  if (ifNoneMatchHits(ctx.request, etag)) return notModified(etag);
  const entry = await ctx.snapshots.readDataset(snapshot, name);
  return jsonResponse(entry.text, { cacheControl: CACHE_SNAPSHOT, etag });
};
