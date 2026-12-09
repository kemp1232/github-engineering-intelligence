import type { JWTVerifyGetKey } from 'jose';
import { authenticate, remoteJwksFactory, type JwksFactory } from './auth';
import type { ApiHandler, RequestContext, RouteParams } from './handlers/context';
import { dataset } from './handlers/datasets';
import { health } from './handlers/health';
import { manifest } from './handlers/manifest';
import { pipelineRuns } from './handlers/pipeline';
import { repositoryDetail, searchRepositories } from './handlers/repositories';
import { errorResponse, HttpError, withoutBody } from './http';
import { SnapshotReader } from './snapshot';

export const API_PREFIX = '/api/';
const MAX_URL_LENGTH = 2048;

interface Route { pattern: readonly string[]; handler: ApiHandler }

// ':name' captures one raw (still percent-encoded) path segment; handlers validate it strictly.
const ROUTES: readonly Route[] = [
  { pattern: ['health'], handler: health },
  { pattern: ['manifest'], handler: manifest },
  { pattern: ['datasets', ':name'], handler: dataset },
  { pattern: ['repositories'], handler: searchRepositories },
  { pattern: ['repositories', ':id'], handler: repositoryDetail },
  { pattern: ['pipeline', 'runs'], handler: pipelineRuns },
];

function matchRoute(segments: readonly string[]): { handler: ApiHandler; params: RouteParams } | null {
  for (const route of ROUTES) {
    if (route.pattern.length !== segments.length) continue;
    const params: RouteParams = {};
    let matched = true;
    route.pattern.forEach((part, i) => {
      const segment = segments[i] ?? '';
      if (part.startsWith(':')) params[part.slice(1)] = segment;
      else if (part !== segment) matched = false;
    });
    if (matched) return { handler: route.handler, params };
  }
  return null;
}

export interface HandlerOptions {
  /** Test seam: JWKS for the configured team domain (defaults to the remote Access certs). */
  getJwks?: JwksFactory | (() => JWTVerifyGetKey);
  /** Test seam: clock used for JWT expiry and timestamps. */
  now?: () => Date;
}

export type FetchHandler = (request: Request, env: Env) => Promise<Response>;

/** Builds the Worker fetch handler. Snapshot caches live as long as the returned handler (one isolate). */
export function createHandler(options: HandlerOptions = {}): FetchHandler {
  const getJwks: JwksFactory = options.getJwks ?? remoteJwksFactory;
  const now = options.now ?? (() => new Date());
  const readers = new WeakMap<R2Bucket, SnapshotReader>();

  const readerFor = (bucket: R2Bucket): SnapshotReader => {
    let reader = readers.get(bucket);
    if (reader === undefined) {
      reader = new SnapshotReader(bucket);
      readers.set(bucket, reader);
    }
    return reader;
  };

  async function handleApi(request: Request, env: Env, url: URL): Promise<Response> {
    // Authentication runs before everything else, including method and route checks.
    await authenticate(request, env, getJwks, now);
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      return errorResponse('method_not_allowed', 'Only GET and HEAD are supported.', { Allow: 'GET, HEAD' });
    }
    if (request.url.length > MAX_URL_LENGTH) throw new HttpError('invalid_parameter', 'Request URL is too long.');
    const segments = url.pathname.slice(API_PREFIX.length).split('/');
    if (segments.length > 1 && segments[segments.length - 1] === '') segments.pop();
    const route = matchRoute(segments);
    if (route === null) throw new HttpError('not_found', 'Unknown API route.');
    const ctx: RequestContext = { request, url, env, snapshots: readerFor(env.GOLD), now };
    return route.handler(ctx, route.params);
  }

  return async (request, env) => {
    const url = new URL(request.url);
    if (!url.pathname.startsWith(API_PREFIX)) {
      // Only reached if the assets layer forwards a non-API path; never serve data here.
      return env.ASSETS.fetch(request);
    }
    let response: Response;
    try {
      response = await handleApi(request, env, url);
    } catch (error) {
      if (error instanceof HttpError) {
        response = errorResponse(error.code, error.message);
      } else {
        console.error(JSON.stringify({
          event: 'api_unhandled_error',
          path: url.pathname,
          error: error instanceof Error ? error.name : 'unknown',
        }));
        response = errorResponse('internal', 'Internal error.');
      }
    }
    return request.method === 'HEAD' ? withoutBody(response) : response;
  };
}
