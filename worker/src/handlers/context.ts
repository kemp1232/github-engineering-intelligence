import type { SnapshotReader } from '../snapshot';

/** Per-request context passed to every API handler. */
export interface RequestContext {
  request: Request;
  url: URL;
  env: Env;
  snapshots: SnapshotReader;
  now: () => Date;
}

/** Path parameters captured by the router. */
export type RouteParams = Record<string, string>;

export type ApiHandler = (ctx: RequestContext, params: RouteParams) => Promise<Response>;

export function isoNow(now: () => Date): string {
  return now().toISOString().replace(/\.\d{3}Z$/, 'Z');
}
