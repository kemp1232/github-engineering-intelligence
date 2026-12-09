import type { ApiError, ApiErrorCode } from './contracts';

/** Headers set on every API response (success, error and 304). */
export const SECURITY_HEADERS: Readonly<Record<string, string>> = {
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
  'X-Frame-Options': 'DENY',
  'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'",
};

/** Snapshot-backed responses: revalidated with the ETag after 60 s, never shared caches. */
export const CACHE_SNAPSHOT = 'private, max-age=60, must-revalidate';
/** Live or error responses. */
export const CACHE_NONE = 'private, no-store';

const STATUS_BY_CODE: Record<ApiErrorCode, number> = {
  invalid_parameter: 400,
  auth_required: 401,
  auth_invalid: 403,
  auth_not_configured: 500,
  not_found: 404,
  unknown_dataset: 404,
  method_not_allowed: 405,
  snapshot_unavailable: 503,
  internal: 500,
};

/** Thrown anywhere in a handler; converted to the consistent `{error:{code,message}}` body. */
export class HttpError extends Error {
  readonly code: ApiErrorCode;
  readonly status: number;

  constructor(code: ApiErrorCode, message: string) {
    super(message);
    this.name = 'HttpError';
    this.code = code;
    this.status = STATUS_BY_CODE[code];
  }
}

function baseHeaders(cacheControl: string): Headers {
  const headers = new Headers(SECURITY_HEADERS);
  headers.set('Content-Type', 'application/json; charset=utf-8');
  headers.set('Cache-Control', cacheControl);
  return headers;
}

export interface JsonOptions {
  status?: number;
  cacheControl?: string;
  etag?: string;
  extraHeaders?: Record<string, string>;
}

/** JSON response. `body` may be a pre-serialized JSON string (snapshot objects are served as stored). */
export function jsonResponse(body: unknown, options: JsonOptions = {}): Response {
  const headers = baseHeaders(options.cacheControl ?? CACHE_NONE);
  if (options.etag !== undefined) headers.set('ETag', options.etag);
  for (const [name, value] of Object.entries(options.extraHeaders ?? {})) headers.set(name, value);
  const text = typeof body === 'string' ? body : JSON.stringify(body);
  return new Response(text, { status: options.status ?? 200, headers });
}

export function errorResponse(code: ApiErrorCode, message: string, extraHeaders?: Record<string, string>): Response {
  const body: ApiError = { error: { code, message } };
  return jsonResponse(body, {
    status: STATUS_BY_CODE[code],
    cacheControl: CACHE_NONE,
    ...(extraHeaders === undefined ? {} : { extraHeaders }),
  });
}

export function notModified(etag: string, cacheControl: string = CACHE_SNAPSHOT): Response {
  const headers = baseHeaders(cacheControl);
  headers.delete('Content-Type');
  headers.set('ETag', etag);
  return new Response(null, { status: 304, headers });
}

/** Weak ETag keyed by snapshot version and the resource discriminator. */
export function snapshotEtag(versionId: string, discriminator: string): string {
  return `W/"${versionId}-${discriminator}"`;
}

/** RFC 9110 weak comparison of If-None-Match against one ETag (supports lists and `*`). */
export function ifNoneMatchHits(request: Request, etag: string): boolean {
  const header = request.headers.get('If-None-Match');
  if (header === null) return false;
  const opaque = (tag: string): string => tag.trim().replace(/^W\//, '');
  const wanted = opaque(etag);
  return header.split(',').some((candidate) => {
    const trimmed = candidate.trim();
    return trimmed === '*' || opaque(trimmed) === wanted;
  });
}

/** Snapshot-backed JSON with ETag and 304 support. */
export function cachedJson(request: Request, etag: string, body: () => unknown): Response {
  if (ifNoneMatchHits(request, etag)) return notModified(etag);
  return jsonResponse(body(), { cacheControl: CACHE_SNAPSHOT, etag });
}

/** HEAD responses keep the GET headers and drop the body. */
export function withoutBody(response: Response): Response {
  return new Response(null, { status: response.status, statusText: response.statusText, headers: response.headers });
}

export async function sha256Hex(data: ArrayBuffer | Uint8Array | string): Promise<string> {
  const bytes = typeof data === 'string' ? new TextEncoder().encode(data) : data;
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}
