import { beforeEach, describe, expect, it } from 'vitest';
import { DASHBOARD_DATASET_NAMES, type DatasetEnvelope } from '../src/contracts';
import { createHarness, expectError, type Harness } from './fakes/harness';
import { currentSnapshot, publishManifest, publishRestamped } from './fakes/r2';

describe('GET /api/datasets/:name', () => {
  let h: Harness;

  beforeEach(async () => {
    h = await createHarness();
  });

  it('allow_listed_ok', async () => {
    const snapshot = currentSnapshot(h.bucket);
    for (const name of DASHBOARD_DATASET_NAMES) {
      const response = await h.fetch(`/api/datasets/${name}`);
      expect(response.status, name).toBe(200);
      const text = await response.text();
      // Served exactly as stored in the snapshot object.
      const ref = snapshot.manifest.datasets[name];
      expect(ref).toBeDefined();
      expect(text).toBe(h.bucket.textOf(ref!.key));
      expect((JSON.parse(text) as DatasetEnvelope<unknown>).dataset).toBe(name);
    }
  });

  it('unknown_404', async () => {
    // Syntactically valid but not allow-listed, including manifest entries that are not dashboards.
    for (const name of ['secrets', 'mart_pr_lifecycle', 'repositories', 'state_contributor_daily']) {
      await expectError(await h.fetch(`/api/datasets/${name}`), 404, 'unknown_dataset');
    }
  });

  it('invalid_name_400', async () => {
    for (const name of ['Overview', 'overview1', 'over-view', 'a'.repeat(41), 'overview.json']) {
      await expectError(await h.fetch(`/api/datasets/${name}`), 400, 'invalid_parameter');
    }
    await expectError(await h.fetch('/api/datasets/overview?x=1'), 400, 'invalid_parameter');
  });

  it('traversal_encoded_rejected', async () => {
    for (const path of [
      '/api/datasets/%2e%2e%2fcurrent',
      '/api/datasets/..%2Fcurrent.json',
      '/api/datasets/%2E%2E%5Cgold',
      '/api/datasets/overview%00',
    ]) {
      await expectError(await h.fetch(path), 400, 'invalid_parameter');
    }
    // Dot segments are normalized by URL parsing: this becomes /gold/current.json, which is not an
    // API path and goes to the static assets binding, never to R2.
    const normalized = await h.fetch('/api/datasets/../../gold/current.json');
    expect(normalized.headers.get('Content-Type')).toBe('text/html');
    expect(h.assetsCalls).toEqual(['https://gei.example.workers.dev/gold/current.json']);
    const up = await h.fetch('/api/datasets/%2e%2e');
    expect(up.status).toBe(404);
    // No R2 key other than pointer, manifest and manifest-listed objects was ever requested.
    const snapshot = currentSnapshot(h.bucket);
    const allowed = new Set([
      'gold/current.json',
      snapshot.manifestKey,
      ...Object.values(snapshot.manifest.datasets).map((ref) => ref.key),
    ]);
    for (const call of h.bucket.calls) expect(allowed.has(call.key), call.key).toBe(true);
  });

  it('missing_pointer_503', async () => {
    h.bucket.delete('gold/current.json');
    await expectError(await h.fetch('/api/datasets/overview'), 503, 'snapshot_unavailable');
  });

  it('manifest_key_outside_gold_503', async () => {
    const pointer = h.bucket.jsonOf('gold/current.json');
    h.bucket.putJson('gold/current.json', { ...pointer, manifest_key: 'bronze/manifest.json' });
    await expectError(await h.fetch('/api/datasets/overview'), 503, 'snapshot_unavailable');

    const h2 = await createHarness();
    const snapshot = currentSnapshot(h2.bucket);
    const datasets = { ...snapshot.manifest.datasets, overview: { ...snapshot.manifest.datasets['overview'], key: 'bronze/year=2026/x.json' } };
    await publishManifest(h2.bucket, '20261202T000000Z-0000000a', { ...snapshot.manifest, datasets });
    await expectError(await h2.fetch('/api/datasets/overview'), 503, 'snapshot_unavailable');
    expect(h2.bucket.calls.some((call) => call.key.startsWith('bronze/'))).toBe(false);
  });

  it('manifest_checksum_mismatch_503', async () => {
    const snapshot = currentSnapshot(h.bucket);
    h.bucket.putText(snapshot.manifestKey, `${h.bucket.textOf(snapshot.manifestKey)} `);
    await expectError(await h.fetch('/api/datasets/overview'), 503, 'snapshot_unavailable');
  });

  it('missing_object_503', async () => {
    const snapshot = currentSnapshot(h.bucket);
    h.bucket.delete(snapshot.manifest.datasets['training']!.key);
    await expectError(await h.fetch('/api/datasets/training'), 503, 'snapshot_unavailable');
  });

  it('object_checksum_mismatch_same_size_503', async () => {
    // Same byte size and still valid JSON: only the sha256 check can catch it.
    const snapshot = currentSnapshot(h.bucket);
    const key = snapshot.manifest.datasets['overview']!.key;
    const original = h.bucket.textOf(key);
    // Bump one digit (never to a leading zero): same length, still parseable JSON.
    const tampered = original.replace(/[0-9]/, (d) => (d === '9' ? '8' : String(Number(d) + 1)));
    expect(tampered.length).toBe(original.length);
    expect(tampered).not.toBe(original);
    expect(() => JSON.parse(tampered)).not.toThrow();
    h.bucket.putText(key, tampered);
    await expectError(await h.fetch('/api/datasets/overview'), 503, 'snapshot_unavailable');
  });

  it('dataset_absent_from_manifest_503', async () => {
    const snapshot = currentSnapshot(h.bucket);
    const { technology: _removed, ...datasets } = snapshot.manifest.datasets;
    await publishManifest(h.bucket, '20261202T000000Z-0000000b', { ...snapshot.manifest, datasets });
    await expectError(await h.fetch('/api/datasets/technology'), 503, 'snapshot_unavailable');
  });

  it('etag_and_304', async () => {
    const { versionId } = currentSnapshot(h.bucket);
    const first = await h.fetch('/api/datasets/overview');
    const etag = first.headers.get('ETag');
    expect(etag).toBe(`W/"${versionId}-overview"`);

    const objectReads = h.bucket.calls.length;
    const second = await h.fetch('/api/datasets/overview', { headers: { 'If-None-Match': etag! } });
    expect(second.status).toBe(304);
    expect(await second.text()).toBe('');
    expect(second.headers.get('ETag')).toBe(etag);
    expect(second.headers.get('X-Content-Type-Options')).toBe('nosniff');
    // 304 needs only the (conditional) pointer read, not the dataset object.
    expect(h.bucket.calls.slice(objectReads).map((call) => call.key)).toEqual(['gold/current.json']);

    const other = await h.fetch('/api/datasets/overview', { headers: { 'If-None-Match': 'W/"stale-overview"' } });
    expect(other.status).toBe(200);
  });

  it('snapshot_mismatch_refused', async () => {
    // A manifest whose objects belong to another snapshot is never served (no mixed snapshots).
    const snapshot = currentSnapshot(h.bucket);
    await publishManifest(h.bucket, '20261202T000000Z-0000000c', snapshot.manifest);
    await expectError(await h.fetch('/api/datasets/overview'), 503, 'snapshot_unavailable');
  });

  it('new_snapshot_changes_etag', async () => {
    const before = (await h.fetch('/api/datasets/overview')).headers.get('ETag');
    await publishRestamped(h.bucket, '20261202T000000Z-0000000d');
    const after = await h.fetch('/api/datasets/overview', { headers: { 'If-None-Match': before! } });
    expect(after.status).toBe(200);
    expect(after.headers.get('ETag')).toBe('W/"20261202T000000Z-0000000d-overview"');
    expect(((await after.json()) as DatasetEnvelope<unknown>).snapshot_version).toBe('20261202T000000Z-0000000d');
  });

  it('cache_control_set', async () => {
    const response = await h.fetch('/api/datasets/contributors');
    expect(response.headers.get('Cache-Control')).toBe('private, max-age=60, must-revalidate');
    const error = await h.fetch('/api/datasets/secrets');
    expect(error.headers.get('Cache-Control')).toBe('private, no-store');
  });

  it('envelope_snapshot_version', async () => {
    const { versionId } = currentSnapshot(h.bucket);
    for (const name of DASHBOARD_DATASET_NAMES) {
      const body = (await (await h.fetch(`/api/datasets/${name}`)).json()) as DatasetEnvelope<unknown>;
      expect(body.snapshot_version).toBe(versionId);
      expect(body.schema_version).toBe(1);
    }
  });

  it('pointer_cached_by_etag', async () => {
    await h.fetch('/api/datasets/overview');
    await h.fetch('/api/datasets/overview');
    const pointerReads = h.bucket.calls.filter((call) => call.key === 'gold/current.json');
    expect(pointerReads.map((call) => call.conditional)).toEqual([false, true]);
    const manifestReads = h.bucket.calls.filter((call) => call.key.endsWith('manifest.json'));
    expect(manifestReads).toHaveLength(1);
  });

  it('storage_error_503', async () => {
    h.bucket.failGets = true;
    await expectError(await h.fetch('/api/datasets/overview'), 503, 'snapshot_unavailable');
  });
});

describe('GET /api/manifest', () => {
  it('summarizes_current_snapshot_without_keys', async () => {
    const h = await createHarness();
    const snapshot = currentSnapshot(h.bucket);
    const response = await h.fetch('/api/manifest');
    expect(response.status).toBe(200);
    expect(response.headers.get('ETag')).toBe(`W/"${snapshot.versionId}-manifest"`);
    const text = await response.text();
    expect(text).not.toContain('gold/');
    const body = JSON.parse(text) as Record<string, unknown>;
    expect(body['version_id']).toBe(snapshot.versionId);
    expect(body['datasets']).toEqual([...DASHBOARD_DATASET_NAMES]);
    expect(body['repositories_indexed']).toBe(8);
    expect((body['coverage'] as { complete_weeks: number }).complete_weeks).toBe(2);
  });
});
