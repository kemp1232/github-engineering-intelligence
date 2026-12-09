// Reads the published Gold snapshot: gold/current.json -> manifest -> allow-listed objects.
// The Worker never builds an R2 key from request input; every key comes from a validated manifest.
import type {
  CoverageSummary, DatasetEnvelope, DatasetName, ISODate, ISODateTime, RepositoryIndexData,
  RepositoryIndexItem, RepositoryShard,
} from './contracts';
import { HttpError, sha256Hex } from './http';

export const POINTER_KEY = 'gold/current.json';
const VERSION_ID = /^\d{8}T\d{6}Z-[0-9a-f]{8}$/;
const SHA256 = /^[0-9a-f]{64}$/;
// Only content-addressed objects under gold/objects/ may be read through a manifest.
const OBJECT_KEY = /^gold\/objects\/[a-z0-9_]{1,64}\/[0-9a-f]{64}\.(json|parquet)$/;
const MAX_MANIFEST_BYTES = 4_000_000;
const MAX_OBJECT_BYTES = 5_000_000;
const OBJECT_CACHE_BYTES = 16_000_000;
const MANIFEST_CACHE_ENTRIES = 4;

export interface ObjectRef { key: string; sha256: string; size_bytes: number; row_count: number; format: 'json' | 'parquet' }

export interface Manifest {
  version_id: string;
  created_at: ISODateTime;
  strategy: string;
  data_range: { start: ISODate | null; end: ISODate | null };
  coverage: CoverageSummary;
  datasets: Record<string, ObjectRef>;
  repo_shards: { count: number; objects: Record<string, ObjectRef> };
}

export interface Snapshot { versionId: string; manifest: Manifest }

interface Pointer { version_id: string; manifest_key: string; manifest_sha256: string }

interface CachedObject { text: string; value: unknown; bytes: number }

function unavailable(message: string): HttpError {
  return new HttpError('snapshot_unavailable', message);
}

function isObjectBody(object: R2Object | R2ObjectBody): object is R2ObjectBody {
  // R2 returns an R2Object without a body when an onlyIf precondition fails.
  return 'body' in object;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function parsePointer(text: string): Pointer {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    throw unavailable('Snapshot pointer is not valid JSON.');
  }
  if (!isRecord(raw) || raw['pointer_version'] !== 1) throw unavailable('Snapshot pointer has an unsupported format.');
  const versionId = raw['version_id'];
  const manifestKey = raw['manifest_key'];
  const manifestSha = raw['manifest_sha256'];
  if (typeof versionId !== 'string' || !VERSION_ID.test(versionId)) throw unavailable('Snapshot pointer has an invalid version.');
  if (typeof manifestKey !== 'string' || manifestKey !== `gold/snapshots/${versionId}/manifest.json`) {
    throw unavailable('Snapshot pointer references a manifest outside gold/snapshots/.');
  }
  if (typeof manifestSha !== 'string' || !SHA256.test(manifestSha)) throw unavailable('Snapshot pointer has an invalid checksum.');
  return { version_id: versionId, manifest_key: manifestKey, manifest_sha256: manifestSha };
}

function parseRef(value: unknown, label: string): ObjectRef {
  if (!isRecord(value)) throw unavailable(`Manifest entry ${label} is malformed.`);
  const { key, sha256, size_bytes: size, row_count: rows, format } = value;
  if (typeof key !== 'string' || !OBJECT_KEY.test(key)) {
    throw unavailable(`Manifest entry ${label} references an object outside gold/objects/.`);
  }
  if (typeof sha256 !== 'string' || !SHA256.test(sha256) || !key.includes(sha256)) {
    throw unavailable(`Manifest entry ${label} has an invalid checksum.`);
  }
  if (typeof size !== 'number' || !Number.isSafeInteger(size) || size < 0) throw unavailable(`Manifest entry ${label} has an invalid size.`);
  if (typeof rows !== 'number' || !Number.isSafeInteger(rows) || rows < 0) throw unavailable(`Manifest entry ${label} has an invalid row count.`);
  if (format !== 'json' && format !== 'parquet') throw unavailable(`Manifest entry ${label} has an invalid format.`);
  return { key, sha256, size_bytes: size, row_count: rows, format };
}

function parseRefMap(value: unknown, label: string): Record<string, ObjectRef> {
  if (!isRecord(value)) throw unavailable(`Manifest ${label} is malformed.`);
  const refs: Record<string, ObjectRef> = {};
  for (const [name, ref] of Object.entries(value)) refs[name] = parseRef(ref, `${label}.${name}`);
  return refs;
}

export function parseManifest(text: string, versionId: string): Manifest {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    throw unavailable('Snapshot manifest is not valid JSON.');
  }
  if (!isRecord(raw) || raw['manifest_version'] !== 1) throw unavailable('Snapshot manifest has an unsupported format.');
  if (raw['version_id'] !== versionId) throw unavailable('Snapshot manifest does not match the pointer.');
  const shards = raw['repo_shards'];
  if (!isRecord(shards) || typeof shards['count'] !== 'number') throw unavailable('Manifest repo_shards is malformed.');
  const dataRange = raw['data_range'];
  const coverage = raw['coverage'];
  if (!isRecord(dataRange) || !isRecord(coverage)) throw unavailable('Snapshot manifest is missing data_range or coverage.');
  return {
    version_id: versionId,
    created_at: String(raw['created_at']),
    strategy: String(raw['strategy']),
    data_range: dataRange as Manifest['data_range'],
    coverage: coverage as unknown as CoverageSummary,
    datasets: parseRefMap(raw['datasets'], 'datasets'),
    repo_shards: { count: shards['count'], objects: parseRefMap(shards['objects'], 'repo_shards') },
  };
}

/** One reader per isolate: caches the pointer by R2 etag, manifests by version and objects by key. */
export class SnapshotReader {
  private pointer: { etag: string; value: Pointer } | null = null;
  private readonly manifests = new Map<string, Manifest>();
  private readonly objects = new Map<string, CachedObject>();
  private objectBytes = 0;
  private readonly indexes = new Map<string, Map<number, RepositoryIndexItem>>();

  constructor(private readonly bucket: R2Bucket) {}

  private async readPointer(): Promise<Pointer> {
    let object: R2Object | R2ObjectBody | null;
    try {
      object = this.pointer === null
        ? await this.bucket.get(POINTER_KEY)
        : await this.bucket.get(POINTER_KEY, { onlyIf: { etagDoesNotMatch: this.pointer.etag } });
    } catch {
      throw unavailable('Snapshot storage is unreachable.');
    }
    if (object === null) {
      this.pointer = null;
      throw unavailable('No snapshot has been published yet.');
    }
    if (!isObjectBody(object)) {
      // Precondition failed: the pointer is unchanged since the cached read.
      if (this.pointer === null) throw unavailable('Snapshot pointer could not be read.');
      return this.pointer.value;
    }
    const value = parsePointer(await object.text());
    this.pointer = { etag: object.etag, value };
    return value;
  }

  private async readManifest(pointer: Pointer): Promise<Manifest> {
    const cached = this.manifests.get(pointer.version_id);
    if (cached !== undefined) return cached;
    let object: R2ObjectBody | null;
    try {
      object = await this.bucket.get(pointer.manifest_key);
    } catch {
      throw unavailable('Snapshot storage is unreachable.');
    }
    if (object === null) throw unavailable('Snapshot manifest is missing.');
    if (object.size > MAX_MANIFEST_BYTES) throw unavailable('Snapshot manifest is too large.');
    const bytes = await object.arrayBuffer();
    if ((await sha256Hex(bytes)) !== pointer.manifest_sha256) throw unavailable('Snapshot manifest checksum mismatch.');
    const manifest = parseManifest(new TextDecoder().decode(bytes), pointer.version_id);
    this.manifests.set(pointer.version_id, manifest);
    while (this.manifests.size > MANIFEST_CACHE_ENTRIES) {
      const oldest = this.manifests.keys().next().value;
      if (oldest === undefined) break;
      this.manifests.delete(oldest);
    }
    return manifest;
  }

  /** Resolves the current snapshot (pointer always re-checked, manifest cached by version). */
  async current(): Promise<Snapshot> {
    const pointer = await this.readPointer();
    const manifest = await this.readManifest(pointer);
    return { versionId: pointer.version_id, manifest };
  }

  /** Reads a JSON object referenced by the manifest; cached by its content-addressed key. */
  async readJson(ref: ObjectRef): Promise<CachedObject> {
    const cached = this.objects.get(ref.key);
    if (cached !== undefined) {
      this.objects.delete(ref.key);
      this.objects.set(ref.key, cached);
      return cached;
    }
    if (ref.format !== 'json') throw unavailable('Snapshot object is not JSON.');
    if (ref.size_bytes > MAX_OBJECT_BYTES) throw unavailable('Snapshot object is too large.');
    let object: R2ObjectBody | null;
    try {
      object = await this.bucket.get(ref.key);
    } catch {
      throw unavailable('Snapshot storage is unreachable.');
    }
    if (object === null) throw unavailable('A snapshot object is missing.');
    if (object.size !== ref.size_bytes) throw unavailable('A snapshot object does not match its manifest entry.');
    const raw = await object.arrayBuffer();
    if ((await sha256Hex(raw)) !== ref.sha256) throw unavailable('A snapshot object checksum does not match its manifest entry.');
    const text = new TextDecoder().decode(raw);
    let value: unknown;
    try {
      value = JSON.parse(text);
    } catch {
      throw unavailable('A snapshot object is not valid JSON.');
    }
    const entry: CachedObject = { text, value, bytes: text.length };
    this.objects.set(ref.key, entry);
    this.objectBytes += entry.bytes;
    for (const [key, old] of this.objects) {
      if (this.objectBytes <= OBJECT_CACHE_BYTES || key === ref.key) break;
      this.objects.delete(key);
      this.objectBytes -= old.bytes;
    }
    return entry;
  }

  /** Dataset envelope as stored; its snapshot_version and dataset must match the manifest. */
  async readDataset(snapshot: Snapshot, name: DatasetName): Promise<CachedObject> {
    const ref = snapshot.manifest.datasets[name];
    if (ref === undefined) throw unavailable(`Dataset '${name}' is not in the current snapshot.`);
    const entry = await this.readJson(ref);
    const envelope = entry.value as Partial<DatasetEnvelope<unknown>> | null;
    if (!isRecord(envelope) || envelope.snapshot_version !== snapshot.versionId || envelope.dataset !== name) {
      throw unavailable(`Dataset '${name}' does not belong to the current snapshot.`);
    }
    return entry;
  }

  async repositoryIndex(snapshot: Snapshot): Promise<{ items: RepositoryIndexItem[]; byId: Map<number, RepositoryIndexItem>; envelope: DatasetEnvelope<RepositoryIndexData> }> {
    const entry = await this.readDataset(snapshot, 'repositories');
    const envelope = entry.value as DatasetEnvelope<RepositoryIndexData>;
    const items = envelope.data?.items;
    if (!Array.isArray(items)) throw unavailable('Repository index is malformed.');
    const ref = snapshot.manifest.datasets['repositories'];
    const cacheKey = ref?.key ?? snapshot.versionId;
    let byId = this.indexes.get(cacheKey);
    if (byId === undefined) {
      byId = new Map(items.map((item) => [item.repo_id, item]));
      this.indexes.clear();
      this.indexes.set(cacheKey, byId);
    }
    return { items, byId, envelope };
  }

  async readShard(snapshot: Snapshot, shard: number): Promise<RepositoryShard> {
    const ref = snapshot.manifest.repo_shards.objects[String(shard)];
    if (ref === undefined) throw unavailable(`Repository shard ${shard} is not in the current snapshot.`);
    const entry = await this.readJson(ref);
    const value = entry.value as Partial<RepositoryShard> | null;
    if (!isRecord(value) || value.snapshot_version !== snapshot.versionId || value.shard !== shard || !isRecord(value.repositories)) {
      throw unavailable(`Repository shard ${shard} does not belong to the current snapshot.`);
    }
    return value as RepositoryShard;
  }
}
