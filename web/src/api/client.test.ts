import { describe, expect, it, vi } from 'vitest';
import { errorBody, jsonResponse } from '@/test/fixtures';
import { ApiClientError, apiGet, describeError } from './client';

async function rejection(promise: Promise<unknown>): Promise<ApiClientError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof ApiClientError) return error;
    throw error;
  }
  throw new Error('expected a rejection');
}

describe('apiGet', () => {
  it('returns parsed JSON and sends a same-origin GET', async () => {
    const fetchMock = vi.fn(async () => jsonResponse({ ok: 1 }));
    vi.stubGlobal('fetch', fetchMock);
    await expect(apiGet('/api/manifest')).resolves.toEqual({ ok: 1 });
    expect(fetchMock).toHaveBeenCalledWith('/api/manifest', expect.objectContaining({ method: 'GET', credentials: 'same-origin' }));
  });

  it('maps the Worker error envelope to code and status', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(errorBody('snapshot_unavailable', 'No snapshot.'), 503)));
    const error = await rejection(apiGet('/api/datasets/overview'));
    expect(error.code).toBe('snapshot_unavailable');
    expect(error.status).toBe(503);
    expect(error.message).toBe('No snapshot.');
    expect(error.retryable).toBe(true);
  });

  it('marks 4xx errors as not retryable', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(errorBody('invalid_parameter', 'bad limit'), 400)));
    const error = await rejection(apiGet('/api/pipeline/runs?limit=999'));
    expect(error.code).toBe('invalid_parameter');
    expect(error.retryable).toBe(false);
  });

  it('reports a non-JSON error body as http_error', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('<html>oops</html>', { status: 502, headers: { 'Content-Type': 'text/html' } })));
    const error = await rejection(apiGet('/api/health'));
    expect(error.code).toBe('http_error');
    expect(error.status).toBe(502);
  });

  it('ignores an unknown error code in the body', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ error: { code: 'pwned', message: 'x' } }, 500)));
    expect((await rejection(apiGet('/api/health'))).code).toBe('http_error');
  });

  it('reports an HTML 200 (Access login page) as invalid_response', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('<html>login</html>', { status: 200, headers: { 'Content-Type': 'text/html' } })));
    const error = await rejection(apiGet('/api/manifest'));
    expect(error.code).toBe('invalid_response');
    expect(error.message).toMatch(/Access session/);
  });

  it('reports malformed JSON as invalid_response', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{not json', { status: 200, headers: { 'Content-Type': 'application/json' } })));
    expect((await rejection(apiGet('/api/manifest'))).code).toBe('invalid_response');
  });

  it('reports a network failure as network_error with status 0', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch'); }));
    const error = await rejection(apiGet('/api/manifest'));
    expect(error.code).toBe('network_error');
    expect(error.status).toBe(0);
    expect(error.retryable).toBe(true);
  });

  it('refuses paths outside /api/', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    await expect(apiGet('https://evil.example/api/x')).rejects.toBeInstanceOf(ApiClientError);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('describes errors for the UI', () => {
    expect(describeError(new ApiClientError('snapshot_unavailable', 503, 'm')).title).toBe('No published snapshot available');
    expect(describeError(new Error('x')).code).toBe('unknown');
  });
});
