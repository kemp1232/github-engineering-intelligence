import { beforeEach, describe, expect, it } from 'vitest';
import type { RepositoryDetailResponse, RepositorySearchResponse } from '../src/contracts';
import { encodeCursor } from '../src/validation';
import { createHarness, expectError, type Harness } from './fakes/harness';
import { currentSnapshot, publishRestamped } from './fakes/r2';

async function search(h: Harness, query: string): Promise<RepositorySearchResponse> {
  const response = await h.fetch(`/api/repositories${query}`);
  expect(response.status).toBe(200);
  return (await response.json()) as RepositorySearchResponse;
}

describe('GET /api/repositories', () => {
  let h: Harness;
  let versionId: string;

  beforeEach(async () => {
    h = await createHarness();
    versionId = currentSnapshot(h.bucket).versionId;
  });

  it('search_case_insensitive', async () => {
    const upper = await search(h, '?q=DUCKDB');
    expect(upper.items.map((item) => item.repository)).toEqual(['duckdb/duckdb']);
    expect(upper.total_matches).toBe(1);
    expect(upper.snapshot_version).toBe(versionId);
    const substring = await search(h, '?q=%20Torch%20');
    expect(substring.items.map((item) => item.repo_id)).toEqual([102]);
    const all = await search(h, '');
    expect(all.total_matches).toBe(8);
    expect(all.next_cursor).toBeNull();
    const none = await search(h, '?q=zzz');
    expect(none.items).toEqual([]);
    expect(none.total_matches).toBe(0);
  });

  it('limit_bounds', async () => {
    expect((await search(h, '?limit=1')).items).toHaveLength(1);
    expect((await search(h, '?limit=100')).items).toHaveLength(8);
    for (const limit of ['0', '101', 'abc', '1.5', '-1', '', '1e2', '99999']) {
      await expectError(await h.fetch(`/api/repositories?limit=${limit}`), 400, 'invalid_parameter');
    }
  });

  it('cursor_roundtrip_and_tamper_400', async () => {
    const pages: number[] = [];
    let cursor: string | null = null;
    let guard = 0;
    do {
      const page: RepositorySearchResponse = await search(h, `?q=o&limit=2${cursor === null ? '' : `&cursor=${cursor}`}`);
      pages.push(...page.items.map((item) => item.repo_id));
      cursor = page.next_cursor;
      guard += 1;
    } while (cursor !== null && guard < 10);
    const full = await search(h, '?q=o&limit=100');
    expect(pages).toEqual(full.items.map((item) => item.repo_id));
    expect(guard).toBe(Math.ceil(full.total_matches / 2));

    const valid = encodeCursor(2, versionId);
    const tampered = [
      `${valid}x`,
      'not*base64',
      btoa(JSON.stringify({ o: -1, v: versionId })).replace(/=+$/, ''),
      btoa(JSON.stringify({ o: 5001, v: versionId })).replace(/=+$/, ''),
      btoa(JSON.stringify({ o: 1.5, v: versionId })).replace(/=+$/, ''),
      btoa(JSON.stringify({ o: 2, v: versionId, x: 1 })).replace(/=+$/, ''),
      btoa('[]'),
      'a'.repeat(600),
    ];
    for (const cursorValue of tampered) {
      await expectError(await h.fetch(`/api/repositories?cursor=${encodeURIComponent(cursorValue)}`), 400, 'invalid_parameter');
    }
  });

  it('cursor_other_snapshot_400', async () => {
    const cursor = encodeCursor(2, '20261101T000000Z-deadbeef');
    await expectError(await h.fetch(`/api/repositories?cursor=${cursor}`), 400, 'invalid_parameter');
    // A cursor issued before a publish is rejected afterwards.
    const issued = (await search(h, '?limit=2')).next_cursor;
    expect(issued).not.toBeNull();
    await publishRestamped(h.bucket, '20261202T000000Z-0000000e');
    await expectError(await h.fetch(`/api/repositories?limit=2&cursor=${issued}`), 400, 'invalid_parameter');
  });

  it('q_too_long_400', async () => {
    expect((await h.fetch(`/api/repositories?q=${'a'.repeat(100)}`)).status).toBe(200);
    await expectError(await h.fetch(`/api/repositories?q=${'a'.repeat(101)}`), 400, 'invalid_parameter');
    await expectError(await h.fetch('/api/repositories?q=a%00b'), 400, 'invalid_parameter');
  });

  it('unknown_or_repeated_params_400', async () => {
    await expectError(await h.fetch('/api/repositories?page=2'), 400, 'invalid_parameter');
    await expectError(await h.fetch('/api/repositories?q=a&q=b'), 400, 'invalid_parameter');
  });

  it('search_etag_and_304', async () => {
    const first = await h.fetch('/api/repositories?q=a&limit=5');
    const etag = first.headers.get('ETag');
    expect(etag).toMatch(new RegExp(`^W/"${versionId}-q-[0-9a-f]{16}"$`));
    const second = await h.fetch('/api/repositories?q=a&limit=5', { headers: { 'If-None-Match': etag! } });
    expect(second.status).toBe(304);
    const different = await h.fetch('/api/repositories?q=a&limit=6');
    expect(different.headers.get('ETag')).not.toBe(etag);
  });

  it('detail_ok', async () => {
    const response = await h.fetch('/api/repositories/105');
    expect(response.status).toBe(200);
    expect(response.headers.get('ETag')).toBe(`W/"${versionId}-repo-105"`);
    const body = (await response.json()) as RepositoryDetailResponse;
    expect(body.snapshot_version).toBe(versionId);
    expect(body.data.repo_id).toBe(105);
    expect(body.data.repository).toBe('duckdb/duckdb');
    expect(body.coverage.complete_weeks).toBe(2);
    const notModified = await h.fetch('/api/repositories/105', { headers: { 'If-None-Match': response.headers.get('ETag')! } });
    expect(notModified.status).toBe(304);
  });

  it('detail_unknown_404', async () => {
    await expectError(await h.fetch('/api/repositories/999999'), 404, 'not_found');
    await expectError(await h.fetch('/api/repositories/9007199254740991'), 404, 'not_found');
  });

  it('detail_missing_shard_503', async () => {
    const snapshot = currentSnapshot(h.bucket);
    h.bucket.delete(snapshot.manifest.repo_shards.objects['41']!.key);
    await expectError(await h.fetch('/api/repositories/105'), 503, 'snapshot_unavailable');
  });

  it('id_invalid_400', async () => {
    for (const id of ['0', '-1', '01', 'abc', '1.0', '12345678901234567', '9007199254740993', '%31%30%35']) {
      await expectError(await h.fetch(`/api/repositories/${id}`), 400, 'invalid_parameter');
    }
  });
});
