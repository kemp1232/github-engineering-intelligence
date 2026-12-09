import { beforeEach, describe, expect, it } from 'vitest';
import type { HealthResponse } from '../src/contracts';
import { SECURITY_HEADERS } from '../src/http';
import { createHarness, expectError, type Harness } from './fakes/harness';
import { currentSnapshot } from './fakes/r2';

describe('router', () => {
  let h: Harness;

  beforeEach(async () => {
    h = await createHarness();
  });

  it('post_405', async () => {
    for (const method of ['POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS']) {
      const response = await h.fetch('/api/datasets/overview', { method });
      await expectError(response, 405, 'method_not_allowed');
      expect(response.headers.get('Allow')).toBe('GET, HEAD');
    }
  });

  it('unknown_api_404_json', async () => {
    for (const path of ['/api/', '/api/unknown', '/api/datasets', '/api/datasets/overview/extra', '/api/pipeline', '/api/repositories/1/2']) {
      await expectError(await h.fetch(path), 404, 'not_found');
    }
  });

  it('security_headers_everywhere', async () => {
    const responses = [
      await h.fetch('/api/health'),
      await h.fetch('/api/manifest'),
      await h.fetch('/api/datasets/overview'),
      await h.fetch('/api/repositories?q=a'),
      await h.fetch('/api/repositories/101'),
      await h.fetch('/api/pipeline/runs'),
      await h.fetchRaw('/api/health'),
      await h.fetch('/api/datasets/overview', { method: 'POST' }),
      await h.fetch('/api/nope'),
      await h.fetch('/api/datasets/overview', { headers: { 'If-None-Match': `W/"${currentSnapshot(h.bucket).versionId}-overview"` } }),
    ];
    expect(responses.map((response) => response.status)).toEqual([200, 200, 200, 200, 200, 200, 401, 405, 404, 304]);
    for (const response of responses) {
      for (const [name, value] of Object.entries(SECURITY_HEADERS)) {
        expect(response.headers.get(name), `${name} on ${response.status}`).toBe(value);
      }
      expect(response.headers.get('Cache-Control')).toMatch(/^private, /);
      if (response.status !== 304) {
        expect(response.headers.get('Content-Type')).toBe('application/json; charset=utf-8');
      }
    }
    expect(SECURITY_HEADERS['Content-Security-Policy']).toBe("default-src 'none'; frame-ancestors 'none'");
  });

  it('head_supported', async () => {
    const get = await h.fetch('/api/datasets/overview');
    const head = await h.fetch('/api/datasets/overview', { method: 'HEAD' });
    expect(head.status).toBe(200);
    expect(await head.text()).toBe('');
    expect(head.headers.get('ETag')).toBe(get.headers.get('ETag'));
    const headError = await h.fetch('/api/datasets/nope', { method: 'HEAD' });
    expect(headError.status).toBe(404);
    expect(await headError.text()).toBe('');
  });

  it('non_api_paths_go_to_assets', async () => {
    const response = await h.fetchRaw('/dashboards/overview');
    expect(response.headers.get('Content-Type')).toBe('text/html');
    expect(h.assetsCalls).toEqual(['https://gei.example.workers.dev/dashboards/overview']);
    expect(h.bucket.calls).toHaveLength(0);
  });

  it('health_ok_and_degraded', async () => {
    const ok = (await (await h.fetch('/api/health')).json()) as HealthResponse;
    expect(ok).toEqual({ status: 'ok', snapshot_version: currentSnapshot(h.bucket).versionId, checked_at: '2026-12-09T12:00:00Z' });
    h.bucket.delete('gold/current.json');
    const degraded = await h.fetch('/api/health');
    expect(degraded.status).toBe(200);
    expect(((await degraded.json()) as HealthResponse).status).toBe('degraded');
    expect(degraded.headers.get('Cache-Control')).toBe('private, no-store');
  });
});
