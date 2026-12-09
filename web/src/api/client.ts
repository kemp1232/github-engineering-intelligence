import type { ApiErrorCode } from './types';

/** Error codes the client can report: the Worker's codes plus client-side failures. */
export type ClientErrorCode = ApiErrorCode | 'network_error' | 'invalid_response' | 'http_error';

/** Every failed API call rejects with this error (never a raw TypeError or SyntaxError). */
export class ApiClientError extends Error {
  readonly code: ClientErrorCode;
  /** HTTP status, or 0 when no response was received. */
  readonly status: number;

  constructor(code: ClientErrorCode, status: number, message: string) {
    super(message);
    this.name = 'ApiClientError';
    this.code = code;
    this.status = status;
  }

  /** Client errors (4xx) are deterministic; retrying them cannot help. */
  get retryable(): boolean {
    return this.status === 0 || this.status >= 500;
  }
}

const API_ERROR_CODES: readonly ApiErrorCode[] = [
  'invalid_parameter', 'auth_required', 'auth_invalid', 'auth_not_configured', 'not_found',
  'unknown_dataset', 'method_not_allowed', 'snapshot_unavailable', 'internal',
];

function isApiErrorCode(value: unknown): value is ApiErrorCode {
  return typeof value === 'string' && (API_ERROR_CODES as readonly string[]).includes(value);
}

function readApiError(body: unknown): { code: ApiErrorCode; message: string } | null {
  if (typeof body !== 'object' || body === null || !('error' in body)) return null;
  const error: unknown = body.error;
  if (typeof error !== 'object' || error === null || !('code' in error) || !('message' in error)) return null;
  if (!isApiErrorCode(error.code) || typeof error.message !== 'string') return null;
  return { code: error.code, message: error.message.slice(0, 500) };
}

const NETWORK_MESSAGE = 'Could not reach the API. If your Cloudflare Access session expired, reload the page to sign in again.';

/**
 * GET a same-origin /api path and parse JSON. Paths are built only by the typed helpers in
 * queries.ts; nothing else is fetched (no credentials or third-party origins in the bundle).
 */
export async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  if (!path.startsWith('/api/')) throw new ApiClientError('invalid_parameter', 0, `Refusing non-API path: ${path}`);
  let response: Response;
  try {
    response = await fetch(path, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      credentials: 'same-origin',
      redirect: 'follow',
      ...(signal === undefined ? {} : { signal }),
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiClientError('network_error', 0, NETWORK_MESSAGE);
  }

  const contentType = response.headers.get('Content-Type') ?? '';
  let body: unknown = null;
  let parsed = false;
  if (contentType.includes('application/json')) {
    try {
      body = await response.json();
      parsed = true;
    } catch {
      parsed = false;
    }
  }

  if (!response.ok) {
    const apiError = readApiError(body);
    if (apiError !== null) throw new ApiClientError(apiError.code, response.status, apiError.message);
    throw new ApiClientError('http_error', response.status, `The API answered with HTTP ${response.status}.`);
  }
  if (!parsed) {
    // An HTML page here usually means an Access login redirect replaced the API response.
    throw new ApiClientError('invalid_response', response.status,
      'The API returned an unexpected response. Reload the page; your Access session may have expired.');
  }
  return body as T;
}

/** Human-readable explanation for an error shown in the UI. */
export function describeError(error: unknown): { title: string; message: string; code: string } {
  if (error instanceof ApiClientError) {
    const titles: Partial<Record<ClientErrorCode, string>> = {
      snapshot_unavailable: 'No published snapshot available',
      auth_required: 'Sign-in required',
      auth_invalid: 'Access denied',
      auth_not_configured: 'API authentication is not configured',
      not_found: 'Not found',
      unknown_dataset: 'Unknown dataset',
      network_error: 'API unreachable',
    };
    return { title: titles[error.code] ?? 'Could not load data', message: error.message, code: error.code };
  }
  return { title: 'Could not load data', message: 'An unexpected error occurred.', code: 'unknown' };
}
