import { beforeEach, describe, expect, it } from 'vitest';
import { createHandler } from '../src/router';
import { BASE, createHarness, expectError, type Harness } from './fakes/harness';
import { AUDIENCE, NOW } from './fakes/jwt';

const PATH = '/api/datasets/overview';

describe('Access JWT authentication', () => {
  let h: Harness;

  beforeEach(async () => {
    h = await createHarness();
  });

  it('missing_jwt_401', async () => {
    await expectError(await h.fetchRaw(PATH), 401, 'auth_required');
    await expectError(await h.fetchRaw(PATH, { headers: { 'Cf-Access-Jwt-Assertion': '  ' } }), 401, 'auth_required');
  });

  it('malformed_403', async () => {
    for (const token of ['not-a-jwt', 'a.b.c', 'x'.repeat(20_000)]) {
      await expectError(await h.fetch(PATH, { headers: { 'Cf-Access-Jwt-Assertion': token } }), 403, 'auth_invalid');
    }
  });

  it('bad_signature_403', async () => {
    const forged = await h.sign({ key: h.signer.otherPrivateKey });
    await expectError(await h.fetch(PATH, { headers: { 'Cf-Access-Jwt-Assertion': forged } }), 403, 'auth_invalid');
    // Tampered payload with the original signature.
    const [header, , signature] = h.token.split('.');
    const payload = btoa(JSON.stringify({ sub: 'admin', aud: AUDIENCE })).replace(/=+$/, '');
    const tampered = `${header}.${payload}.${signature}`;
    await expectError(await h.fetch(PATH, { headers: { 'Cf-Access-Jwt-Assertion': tampered } }), 403, 'auth_invalid');
  });

  it('expired_403', async () => {
    const expired = await h.sign({
      issuedAt: new Date(NOW.getTime() - 7_200_000),
      expiresAt: new Date(NOW.getTime() - 3_600_000),
    });
    await expectError(await h.fetch(PATH, { headers: { 'Cf-Access-Jwt-Assertion': expired } }), 403, 'auth_invalid');
  });

  it('wrong_aud_403', async () => {
    const token = await h.sign({ audience: 'another-application' });
    await expectError(await h.fetch(PATH, { headers: { 'Cf-Access-Jwt-Assertion': token } }), 403, 'auth_invalid');
  });

  it('wrong_iss_403', async () => {
    const token = await h.sign({ issuer: 'https://evil.cloudflareaccess.com' });
    await expectError(await h.fetch(PATH, { headers: { 'Cf-Access-Jwt-Assertion': token } }), 403, 'auth_invalid');
  });

  it('valid_200', async () => {
    const response = await h.fetch(PATH);
    expect(response.status).toBe(200);
    const body = (await response.json()) as { dataset: string };
    expect(body.dataset).toBe('overview');
  });

  it('head_requires_jwt', async () => {
    const response = await h.fetchRaw(PATH, { method: 'HEAD' });
    expect(response.status).toBe(401);
    expect(await response.text()).toBe('');
    const ok = await h.fetch(PATH, { method: 'HEAD' });
    expect(ok.status).toBe(200);
  });

  it('auth_runs_before_method_and_route_checks', async () => {
    await expectError(await h.fetchRaw('/api/nope', { method: 'POST' }), 401, 'auth_required');
    await expectError(await h.fetchRaw('/api/nope'), 401, 'auth_required');
  });

  it('dev_bypass_only_in_development', async () => {
    const unset = { ACCESS_TEAM_DOMAIN: '', ACCESS_AUD: '' };
    const dev = await h.fetchRaw(PATH, {}, { ...unset, ENVIRONMENT: 'development' });
    expect(dev.status).toBe(200);
    for (const environment of ['production', 'staging', 'Development', '']) {
      await expectError(await h.fetchRaw(PATH, {}, { ...unset, ENVIRONMENT: environment }), 500, 'auth_not_configured');
    }
    // With Access configured, development still verifies the JWT.
    await expectError(await h.fetchRaw(PATH, {}, { ENVIRONMENT: 'development' }), 401, 'auth_required');
  });

  it('unset_config_fails_closed_in_production', async () => {
    const valid = { headers: { 'Cf-Access-Jwt-Assertion': h.token } };
    await expectError(await h.fetchRaw(PATH, valid, { ACCESS_TEAM_DOMAIN: '' }), 500, 'auth_not_configured');
    await expectError(await h.fetchRaw(PATH, valid, { ACCESS_AUD: '' }), 500, 'auth_not_configured');
    await expectError(await h.fetchRaw(PATH, valid, { ACCESS_TEAM_DOMAIN: 'https://bad/../domain' }), 500, 'auth_not_configured');
  });

  it('jwks_failure_fails_closed', async () => {
    const handler = createHandler({
      getJwks: () => async () => {
        throw new Error('certs unreachable');
      },
      now: () => NOW,
    });
    const response = await handler(
      new Request(`${BASE}${PATH}`, { headers: { 'Cf-Access-Jwt-Assertion': h.token } }),
      h.env,
    );
    await expectError(response, 403, 'auth_invalid');
  });
});
