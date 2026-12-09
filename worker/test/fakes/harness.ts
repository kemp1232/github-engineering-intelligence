// Builds a handler wired to fake bindings seeded from fixtures/snapshot.
import { expect } from 'vitest';
import { createHandler } from '../../src/router';
import { FakeD1Database } from './d1';
import { AUDIENCE, createSigner, NOW, signToken, TEAM_DOMAIN, type TestSigner, type TokenOptions } from './jwt';
import { FakeR2Bucket, loadFixtureBucket } from './r2';

export const BASE = 'https://gei.example.workers.dev';

export interface Harness {
  bucket: FakeR2Bucket;
  db: FakeD1Database;
  signer: TestSigner;
  env: Env;
  token: string;
  assetsCalls: string[];
  /** Authenticated request (valid JWT unless overridden in init.headers). */
  fetch(path: string, init?: RequestInit): Promise<Response>;
  /** Request without any added credentials. */
  fetchRaw(path: string, init?: RequestInit, env?: Partial<Env>): Promise<Response>;
  sign(options?: TokenOptions): Promise<string>;
}

export async function createHarness(options: { bucket?: FakeR2Bucket } = {}): Promise<Harness> {
  const bucket = options.bucket ?? (await loadFixtureBucket());
  const db = new FakeD1Database();
  const signer = await createSigner();
  const assetsCalls: string[] = [];
  const env = {
    GOLD: bucket.asBinding(),
    DB: db.asBinding(),
    ASSETS: {
      fetch: async (input: Request | string) => {
        assetsCalls.push(typeof input === 'string' ? input : input.url);
        return new Response('<!doctype html>', { headers: { 'Content-Type': 'text/html' } });
      },
    } as unknown as Fetcher,
    ENVIRONMENT: 'production',
    ACCESS_TEAM_DOMAIN: TEAM_DOMAIN,
    ACCESS_AUD: AUDIENCE,
  } satisfies Env;
  const handler = createHandler({ getJwks: () => signer.jwks, now: () => NOW });
  const token = await signToken(signer);

  const fetchRaw = (path: string, init: RequestInit = {}, overrides: Partial<Env> = {}): Promise<Response> =>
    handler(new Request(`${BASE}${path}`, init), { ...env, ...overrides });

  return {
    bucket,
    db,
    signer,
    env,
    token,
    assetsCalls,
    fetchRaw,
    fetch(path, init = {}) {
      const headers = new Headers(init.headers);
      if (!headers.has('Cf-Access-Jwt-Assertion')) headers.set('Cf-Access-Jwt-Assertion', token);
      return fetchRaw(path, { ...init, headers });
    },
    sign: (tokenOptions) => signToken(signer, tokenOptions),
  };
}

export async function expectError(response: Response, status: number, code: string): Promise<void> {
  expect(response.status).toBe(status);
  expect(response.headers.get('Content-Type')).toBe('application/json; charset=utf-8');
  const body = (await response.json()) as { error?: { code?: string; message?: unknown } };
  expect(body.error?.code).toBe(code);
  expect(typeof body.error?.message).toBe('string');
}
