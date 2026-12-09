// Cloudflare Access JWT verification (Cf-Access-Jwt-Assertion), fail closed.
import { createRemoteJWKSet, errors, jwtVerify, type JWTVerifyGetKey } from 'jose';
import { HttpError } from './http';

export const ACCESS_JWT_HEADER = 'Cf-Access-Jwt-Assertion';
const TEAM_DOMAIN = /^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/;
const MAX_TOKEN_LENGTH = 16_384;
const CLOCK_TOLERANCE_SECONDS = 30;

export interface AuthEnv { ENVIRONMENT?: string; ACCESS_TEAM_DOMAIN?: string; ACCESS_AUD?: string }

export type JwksFactory = (teamDomain: string) => JWTVerifyGetKey;

const remoteJwks = new Map<string, JWTVerifyGetKey>();

/** Remote JWKS per team domain, cached per isolate (jose caches and rotates keys itself). */
export const remoteJwksFactory: JwksFactory = (teamDomain) => {
  let jwks = remoteJwks.get(teamDomain);
  if (jwks === undefined) {
    jwks = createRemoteJWKSet(new URL(`https://${teamDomain}/cdn-cgi/access/certs`));
    remoteJwks.set(teamDomain, jwks);
  }
  return jwks;
};

export interface AuthResult { subject: string | null; bypassed: boolean }

/**
 * Verifies the Access JWT. Throws HttpError:
 * - auth_not_configured (500) when team domain or audience is unset outside development;
 * - auth_required (401) when the header is missing;
 * - auth_invalid (403) for a malformed token, bad signature, expired token, wrong aud or iss.
 */
export async function authenticate(
  request: Request,
  env: AuthEnv,
  getJwks: JwksFactory,
  now: () => Date,
): Promise<AuthResult> {
  const team = (env.ACCESS_TEAM_DOMAIN ?? '').trim().toLowerCase();
  const audience = (env.ACCESS_AUD ?? '').trim();
  if (team === '' || audience === '') {
    if (env.ENVIRONMENT === 'development') return { subject: null, bypassed: true };
    throw new HttpError('auth_not_configured', 'Access authentication is not configured.');
  }
  if (!TEAM_DOMAIN.test(team)) {
    throw new HttpError('auth_not_configured', 'Access authentication is not configured.');
  }

  const token = request.headers.get(ACCESS_JWT_HEADER);
  if (token === null || token.trim() === '') {
    throw new HttpError('auth_required', 'Authentication required.');
  }
  if (token.length > MAX_TOKEN_LENGTH) throw new HttpError('auth_invalid', 'Invalid access token.');

  try {
    const { payload } = await jwtVerify(token.trim(), getJwks(team), {
      issuer: `https://${team}`,
      audience,
      algorithms: ['RS256'],
      requiredClaims: ['exp', 'iat'],
      clockTolerance: CLOCK_TOLERANCE_SECONDS,
      currentDate: now(),
    });
    return { subject: typeof payload.sub === 'string' ? payload.sub : null, bypassed: false };
  } catch (error) {
    // Never log the token. JWKS fetch failures also fail closed.
    const code = error instanceof errors.JOSEError ? error.code : 'ERR_UNKNOWN';
    console.warn(JSON.stringify({ event: 'access_jwt_rejected', code }));
    throw new HttpError('auth_invalid', 'Invalid access token.');
  }
}
