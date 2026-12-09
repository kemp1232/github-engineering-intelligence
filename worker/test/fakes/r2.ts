// In-memory R2 bucket implementing the subset of R2Bucket the Worker uses (get with onlyIf, head).
import { readdir, readFile } from 'node:fs/promises';

export const FIXTURE_DIR = new URL('../../../fixtures/snapshot/', import.meta.url);

interface StoredObject { bytes: Uint8Array; etag: string; uploaded: Date }

let etagCounter = 0;

class FakeR2Object {
  readonly key: string;
  readonly version: string;
  readonly size: number;
  readonly etag: string;
  readonly httpEtag: string;
  readonly uploaded: Date;
  readonly checksums = {};
  readonly storageClass = 'Standard';

  constructor(key: string, stored: StoredObject) {
    this.key = key;
    this.version = stored.etag;
    this.size = stored.bytes.byteLength;
    this.etag = stored.etag;
    this.httpEtag = `"${stored.etag}"`;
    this.uploaded = stored.uploaded;
  }

  writeHttpMetadata(): void {}
}

class FakeR2ObjectBody extends FakeR2Object {
  private readonly bytesValue: Uint8Array;

  constructor(key: string, stored: StoredObject) {
    super(key, stored);
    this.bytesValue = stored.bytes;
  }

  get body(): ReadableStream {
    return new Blob([this.bytesValue.slice()]).stream();
  }

  get bodyUsed(): boolean {
    return false;
  }

  async arrayBuffer(): Promise<ArrayBuffer> {
    return this.bytesValue.slice().buffer;
  }

  async bytes(): Promise<Uint8Array> {
    return this.bytesValue.slice();
  }

  async text(): Promise<string> {
    return new TextDecoder().decode(this.bytesValue);
  }

  async json<T>(): Promise<T> {
    return JSON.parse(await this.text()) as T;
  }

  async blob(): Promise<Blob> {
    return new Blob([this.bytesValue.slice()]);
  }
}

export interface GetCall { key: string; conditional: boolean }

export class FakeR2Bucket {
  readonly objects = new Map<string, StoredObject>();
  readonly calls: GetCall[] = [];
  failGets = false;

  putBytes(key: string, bytes: Uint8Array): void {
    etagCounter += 1;
    this.objects.set(key, { bytes, etag: `etag-${etagCounter}`, uploaded: new Date(0) });
  }

  putText(key: string, text: string): void {
    this.putBytes(key, new TextEncoder().encode(text));
  }

  putJson(key: string, value: unknown): void {
    this.putText(key, JSON.stringify(value));
  }

  textOf(key: string): string {
    const stored = this.objects.get(key);
    if (stored === undefined) throw new Error(`fake R2: no object ${key}`);
    return new TextDecoder().decode(stored.bytes);
  }

  jsonOf<T = Record<string, unknown>>(key: string): T {
    return JSON.parse(this.textOf(key)) as T;
  }

  delete(key: string): void {
    this.objects.delete(key);
  }

  async head(key: string): Promise<FakeR2Object | null> {
    const stored = this.objects.get(key);
    return stored === undefined ? null : new FakeR2Object(key, stored);
  }

  async get(key: string, options?: { onlyIf?: { etagDoesNotMatch?: string; etagMatches?: string } }): Promise<FakeR2Object | FakeR2ObjectBody | null> {
    this.calls.push({ key, conditional: options?.onlyIf !== undefined });
    if (this.failGets) throw new Error('fake R2: unreachable');
    const stored = this.objects.get(key);
    if (stored === undefined) return null;
    const onlyIf = options?.onlyIf;
    if (onlyIf?.etagDoesNotMatch !== undefined && onlyIf.etagDoesNotMatch === stored.etag) {
      return new FakeR2Object(key, stored);
    }
    if (onlyIf?.etagMatches !== undefined && onlyIf.etagMatches !== stored.etag) {
      return new FakeR2Object(key, stored);
    }
    return new FakeR2ObjectBody(key, stored);
  }

  asBinding(): R2Bucket {
    return this as unknown as R2Bucket;
  }
}

async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}

/** Bucket seeded with every JSON object of the golden snapshot in fixtures/snapshot. */
export async function loadFixtureBucket(): Promise<FakeR2Bucket> {
  const bucket = new FakeR2Bucket();
  const entries = await readdir(FIXTURE_DIR, { recursive: true });
  for (const relative of entries) {
    if (!relative.endsWith('.json')) continue;
    const key = relative.split('\\').join('/');
    bucket.putBytes(key, new Uint8Array(await readFile(new URL(key, FIXTURE_DIR))));
  }
  return bucket;
}

export interface FixtureSnapshot {
  versionId: string;
  manifestKey: string;
  manifest: Record<string, unknown> & {
    datasets: Record<string, { key: string; size_bytes: number }>;
    repo_shards: { count: number; objects: Record<string, { key: string; size_bytes: number }> };
  };
}

export function currentSnapshot(bucket: FakeR2Bucket): FixtureSnapshot {
  const pointer = bucket.jsonOf<{ version_id: string; manifest_key: string }>('gold/current.json');
  return {
    versionId: pointer.version_id,
    manifestKey: pointer.manifest_key,
    manifest: bucket.jsonOf(pointer.manifest_key),
  };
}

/** Writes a manifest for `versionId` and moves the pointer to it (with a correct checksum). */
export async function publishManifest(bucket: FakeR2Bucket, versionId: string, manifest: Record<string, unknown>): Promise<void> {
  const manifestKey = `gold/snapshots/${versionId}/manifest.json`;
  const text = JSON.stringify({ ...manifest, version_id: versionId });
  bucket.putText(manifestKey, text);
  bucket.putJson('gold/current.json', {
    pointer_version: 1,
    version_id: versionId,
    manifest_key: manifestKey,
    manifest_sha256: await sha256Hex(text),
    published_at: '2026-12-02T00:00:00Z',
  });
}

/** Publishes a new snapshot whose JSON datasets and shards are re-stamped with `versionId`. */
export async function publishRestamped(bucket: FakeR2Bucket, versionId: string): Promise<void> {
  const snapshot = currentSnapshot(bucket);
  const restamp = async (ref: { key: string; size_bytes: number }): Promise<Record<string, unknown>> => {
    if (!ref.key.endsWith('.json')) return { ...ref };
    const text = JSON.stringify({ ...bucket.jsonOf(ref.key), snapshot_version: versionId });
    const sha = await sha256Hex(text);
    const key = ref.key.replace(/[0-9a-f]{64}\.json$/, `${sha}.json`);
    bucket.putText(key, text);
    return { ...ref, key, sha256: sha, size_bytes: new TextEncoder().encode(text).byteLength };
  };
  const datasets: Record<string, unknown> = {};
  for (const [name, ref] of Object.entries(snapshot.manifest.datasets)) datasets[name] = await restamp(ref);
  const shards: Record<string, unknown> = {};
  for (const [shard, ref] of Object.entries(snapshot.manifest.repo_shards.objects)) shards[shard] = await restamp(ref);
  await publishManifest(bucket, versionId, {
    ...snapshot.manifest,
    datasets,
    repo_shards: { ...snapshot.manifest.repo_shards, objects: shards },
  });
}
