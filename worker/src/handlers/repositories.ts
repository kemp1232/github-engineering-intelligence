import type { RepositoryDetailResponse, RepositorySearchResponse } from '../contracts';
import { cachedJson, HttpError, sha256Hex, snapshotEtag } from '../http';
import {
  decodeCursor, encodeCursor, MAX_CURSOR_OFFSET, parseLimit, parseQuery, parseRepoId, readParams, SEARCH_LIMIT,
} from '../validation';
import type { ApiHandler } from './context';

/** GET /api/repositories?q=&limit=&cursor=: case-insensitive substring search over the bounded index. */
export const searchRepositories: ApiHandler = async (ctx) => {
  const params = readParams(ctx.url, ['q', 'limit', 'cursor']);
  const query = parseQuery(params.get('q'));
  const limit = parseLimit(params.get('limit'), SEARCH_LIMIT);
  const snapshot = await ctx.snapshots.current();
  const offset = decodeCursor(params.get('cursor'), snapshot.versionId);

  const discriminator = (await sha256Hex(JSON.stringify([query, limit, offset]))).slice(0, 16);
  const etag = snapshotEtag(snapshot.versionId, `q-${discriminator}`);
  const index = await ctx.snapshots.repositoryIndex(snapshot);
  return cachedJson(ctx.request, etag, () => {
    const matches = query === ''
      ? index.items
      : index.items.filter((item) => item.repository.toLowerCase().includes(query));
    const end = offset + limit;
    const body: RepositorySearchResponse = {
      items: matches.slice(offset, end),
      next_cursor: end < matches.length && end <= MAX_CURSOR_OFFSET ? encodeCursor(end, snapshot.versionId) : null,
      total_matches: matches.length,
      snapshot_version: snapshot.versionId,
    };
    return body;
  });
};

/** GET /api/repositories/:id: repository detail from its shard; ids outside the index are 404. */
export const repositoryDetail: ApiHandler = async (ctx, params) => {
  readParams(ctx.url, []);
  const repoId = parseRepoId(params['id'] ?? '');
  const snapshot = await ctx.snapshots.current();
  const index = await ctx.snapshots.repositoryIndex(snapshot);
  const item = index.byId.get(repoId);
  if (item === undefined) throw new HttpError('not_found', `Repository ${repoId} is not in the current index.`);

  const etag = snapshotEtag(snapshot.versionId, `repo-${repoId}`);
  const shard = await ctx.snapshots.readShard(snapshot, item.shard);
  const detail = shard.repositories[String(repoId)];
  if (detail === undefined) {
    throw new HttpError('snapshot_unavailable', `Repository ${repoId} is missing from its detail shard.`);
  }
  return cachedJson(ctx.request, etag, () => {
    const body: RepositoryDetailResponse = {
      schema_version: 1,
      snapshot_version: snapshot.versionId,
      generated_at: shard.generated_at,
      data_range: snapshot.manifest.data_range,
      coverage: snapshot.manifest.coverage,
      data: detail,
    };
    return body;
  });
};
