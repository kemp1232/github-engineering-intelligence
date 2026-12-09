import { DASHBOARD_DATASET_NAMES, type DashboardDatasetName } from './contracts';
import { HttpError } from './http';

export const DATASET_SEGMENT = /^[a-z_]{1,40}$/;
export const REPO_ID_SEGMENT = /^[1-9]\d{0,15}$/;
export const MAX_QUERY_LENGTH = 100;
export const SEARCH_LIMIT = { min: 1, max: 100, default: 25 } as const;
export const RUNS_LIMIT = { min: 1, max: 50, default: 20 } as const;
export const MAX_CURSOR_OFFSET = 5000;
const MAX_CURSOR_LENGTH = 512;
const INTEGER = /^\d{1,4}$/;
// Printable text only: no C0/C1 control characters.
const CONTROL_CHARS = /[\u0000-\u001f\u007f-\u009f]/;

/** Rejects unknown and repeated query parameters; returns the single value of each allowed one. */
export function readParams(url: URL, allowed: readonly string[]): Map<string, string> {
  const values = new Map<string, string>();
  for (const [name, value] of url.searchParams) {
    if (!allowed.includes(name)) {
      throw new HttpError('invalid_parameter', `Unknown query parameter '${name.slice(0, 40)}'.`);
    }
    if (values.has(name)) throw new HttpError('invalid_parameter', `Query parameter '${name}' is repeated.`);
    values.set(name, value);
  }
  return values;
}

export function parseLimit(raw: string | undefined, bounds: { min: number; max: number; default: number }): number {
  if (raw === undefined) return bounds.default;
  if (!INTEGER.test(raw)) {
    throw new HttpError('invalid_parameter', `limit must be an integer between ${bounds.min} and ${bounds.max}.`);
  }
  const value = Number(raw);
  if (value < bounds.min || value > bounds.max) {
    throw new HttpError('invalid_parameter', `limit must be an integer between ${bounds.min} and ${bounds.max}.`);
  }
  return value;
}

export function parseQuery(raw: string | undefined): string {
  if (raw === undefined) return '';
  if (raw.length > MAX_QUERY_LENGTH) {
    throw new HttpError('invalid_parameter', `q must be at most ${MAX_QUERY_LENGTH} characters.`);
  }
  if (CONTROL_CHARS.test(raw)) throw new HttpError('invalid_parameter', 'q contains control characters.');
  return raw.trim().toLowerCase();
}

/** Dataset path segment: syntax first (400), then the allow-list (404). */
export function parseDatasetName(segment: string): DashboardDatasetName {
  if (!DATASET_SEGMENT.test(segment)) {
    throw new HttpError('invalid_parameter', 'Dataset name must match ^[a-z_]{1,40}$.');
  }
  const name = DASHBOARD_DATASET_NAMES.find((candidate) => candidate === segment);
  if (name === undefined) throw new HttpError('unknown_dataset', `Unknown dataset '${segment}'.`);
  return name;
}

export function parseRepoId(segment: string): number {
  if (!REPO_ID_SEGMENT.test(segment)) {
    throw new HttpError('invalid_parameter', 'Repository id must be a positive integer.');
  }
  const value = Number(segment);
  if (!Number.isSafeInteger(value)) {
    throw new HttpError('invalid_parameter', 'Repository id must be at most 2^53-1.');
  }
  return value;
}

// ---- search cursor: base64url(JSON {o: offset, v: snapshot_version}) ----

interface CursorPayload { o: number; v: string }

function base64UrlEncode(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function base64UrlDecode(text: string): string {
  if (!/^[A-Za-z0-9_-]+$/.test(text)) throw new Error('not base64url');
  const padded = text.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (text.length % 4)) % 4);
  const binary = atob(padded);
  const bytes = Uint8Array.from(binary, (char) => char.charCodeAt(0));
  return new TextDecoder('utf-8', { fatal: true, ignoreBOM: false }).decode(bytes);
}

export function encodeCursor(offset: number, snapshotVersion: string): string {
  const payload: CursorPayload = { o: offset, v: snapshotVersion };
  return base64UrlEncode(JSON.stringify(payload));
}

/** Returns the offset; a malformed cursor or one from another snapshot is a 400. */
export function decodeCursor(raw: string | undefined, snapshotVersion: string): number {
  if (raw === undefined) return 0;
  const invalid = new HttpError('invalid_parameter', 'cursor is invalid.');
  if (raw.length === 0 || raw.length > MAX_CURSOR_LENGTH) throw invalid;
  let payload: unknown;
  try {
    payload = JSON.parse(base64UrlDecode(raw));
  } catch {
    throw invalid;
  }
  if (typeof payload !== 'object' || payload === null || Array.isArray(payload)) throw invalid;
  const keys = Object.keys(payload).sort();
  if (keys.length !== 2 || keys[0] !== 'o' || keys[1] !== 'v') throw invalid;
  const { o, v } = payload as Record<string, unknown>;
  if (typeof o !== 'number' || !Number.isInteger(o) || o < 0 || o > MAX_CURSOR_OFFSET) throw invalid;
  if (typeof v !== 'string') throw invalid;
  if (v !== snapshotVersion) {
    throw new HttpError('invalid_parameter', 'cursor belongs to another snapshot; restart the search.');
  }
  return o;
}
