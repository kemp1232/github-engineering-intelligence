// Local Access-like signer: an RS256 key pair exposed through a local JWKS (no network).
import { createLocalJWKSet, exportJWK, generateKeyPair, SignJWT, type JWTVerifyGetKey } from 'jose';

export const TEAM_DOMAIN = 'gei-test.cloudflareaccess.com';
export const AUDIENCE = 'test-audience-tag';
export const ISSUER = `https://${TEAM_DOMAIN}`;
export const NOW = new Date('2026-12-09T12:00:00Z');

type SigningKey = Awaited<ReturnType<typeof generateKeyPair>>['privateKey'];

export interface TestSigner {
  jwks: JWTVerifyGetKey;
  privateKey: SigningKey;
  otherPrivateKey: SigningKey;
}

export async function createSigner(): Promise<TestSigner> {
  const { publicKey, privateKey } = await generateKeyPair('RS256', { extractable: true });
  const other = await generateKeyPair('RS256');
  const jwk = { ...(await exportJWK(publicKey)), kid: 'test-key', alg: 'RS256', use: 'sig' };
  return { jwks: createLocalJWKSet({ keys: [jwk] }), privateKey, otherPrivateKey: other.privateKey };
}

export interface TokenOptions {
  audience?: string;
  issuer?: string;
  expiresAt?: Date;
  issuedAt?: Date;
  key?: SigningKey;
}

export async function signToken(signer: TestSigner, options: TokenOptions = {}): Promise<string> {
  const issuedAt = options.issuedAt ?? new Date(NOW.getTime() - 60_000);
  const expiresAt = options.expiresAt ?? new Date(NOW.getTime() + 3_600_000);
  return new SignJWT({ email: 'analyst@example.com' })
    .setProtectedHeader({ alg: 'RS256', kid: 'test-key' })
    .setSubject('user-1')
    .setIssuer(options.issuer ?? ISSUER)
    .setAudience(options.audience ?? AUDIENCE)
    .setIssuedAt(Math.floor(issuedAt.getTime() / 1000))
    .setExpirationTime(Math.floor(expiresAt.getTime() / 1000))
    .sign(options.key ?? signer.privateKey);
}
