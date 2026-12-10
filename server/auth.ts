import crypto from 'crypto';
import type { NextFunction, Request, Response } from 'express';
import { getUserById, readDb, writeDb } from './db.ts';
import type { PublicUser, UserRecord, UserRole } from './types.ts';

const JWT_SECRET_KEY =
  process.env.JWT_SECRET && process.env.JWT_SECRET.trim().length >= 16
    ? process.env.JWT_SECRET.trim()
    : crypto.randomBytes(32).toString('hex');

const TOKEN_TTL_SECONDS = 60 * 60 * 12; // 12 hours

export interface JwtPayload {
  sub: string;
  jti: string;
  role: UserRole;
  email: string;
  iat: number;
  exp: number;
}

export interface AuthenticatedRequest extends Request {
  user?: PublicUser;
  tokenPayload?: JwtPayload;
}

export function sanitizeUser(user: UserRecord): PublicUser {
  return {
    id: user.id,
    fullName: user.fullName,
    email: user.email,
    role: user.role,
    campusId: user.campusId,
    department: user.department,
    phone: user.phone,
    createdAt: user.createdAt,
  };
}

export function validatePasswordStrength(password: string): string | null {
  if (password.length < 8) {
    return 'Password must be at least 8 characters long.';
  }
  if (password.length > 128) {
    return 'Password must not exceed 128 characters.';
  }
  if (!/[A-Za-z]/.test(password) || !/[0-9]/.test(password)) {
    return 'Password must contain at least one letter and one number.';
  }
  return null;
}

export function hashPassword(password: string): string {
  const salt = crypto.randomBytes(16).toString('hex');
  const derived = crypto.scryptSync(password, salt, 64).toString('hex');
  return `${salt}:${derived}`;
}

export function verifyPassword(password: string, storedHash: string): boolean {
  const parts = storedHash.split(':');
  if (parts.length !== 2) return false;
  const [salt, expectedHex] = parts;
  if (!salt || !expectedHex) return false;
  const derived = crypto.scryptSync(password, salt, 64);
  const expected = Buffer.from(expectedHex, 'hex');
  if (derived.length !== expected.length) return false;
  return crypto.timingSafeEqual(derived, expected);
}

export function verifyConstantTimeSecret(candidate: string, expected: string): boolean {
  const a = Buffer.from(candidate, 'utf8');
  const b = Buffer.from(expected, 'utf8');
  if (a.length !== b.length) return false;
  return crypto.timingSafeEqual(a, b);
}

function base64UrlEncode(input: Buffer | string): string {
  return Buffer.from(input)
    .toString('base64')
    .replace(/=/g, '')
    .replace(/\+/g, '-')
    .replace(/\//g, '_');
}

function base64UrlDecode(input: string): string {
  const padded = input.replace(/-/g, '+').replace(/_/g, '/');
  const padLen = (4 - (padded.length % 4)) % 4;
  return Buffer.from(padded + '='.repeat(padLen), 'base64').toString('utf8');
}

export function signAccessToken(user: UserRecord): string {
  const now = Math.floor(Date.now() / 1000);
  const header = base64UrlEncode(JSON.stringify({ alg: 'HS256', typ: 'JWT' }));
  const payload = base64UrlEncode(
    JSON.stringify({
      sub: user.id,
      jti: crypto.randomUUID(),
      role: user.role,
      email: user.email,
      iat: now,
      exp: now + TOKEN_TTL_SECONDS,
    } satisfies JwtPayload)
  );
  const signature = base64UrlEncode(
    crypto.createHmac('sha256', JWT_SECRET_KEY).update(`${header}.${payload}`).digest()
  );
  return `${header}.${payload}.${signature}`;
}

export function revokeAccessToken(jti: string, expiresAt: number): void {
  const db = readDb();
  const nowSec = Math.floor(Date.now() / 1000);
  db.revokedTokens = db.revokedTokens.filter((entry) => entry.expiresAt > nowSec);
  if (!db.revokedTokens.some((entry) => entry.jti === jti)) {
    db.revokedTokens.push({
      jti,
      expiresAt,
      revokedAt: new Date().toISOString(),
    });
  }
  writeDb(db);
}

export function isTokenRevoked(jti: string): boolean {
  const db = readDb();
  return db.revokedTokens.some((entry) => entry.jti === jti);
}

export function verifyAccessToken(token: string): JwtPayload | null {
  try {
    const segments = token.split('.');
    if (segments.length !== 3) return null;
    const [header, payload, signature] = segments;
    const expectedSig = base64UrlEncode(
      crypto.createHmac('sha256', JWT_SECRET_KEY).update(`${header}.${payload}`).digest()
    );
    const sigBuf = Buffer.from(signature, 'utf8');
    const expBuf = Buffer.from(expectedSig, 'utf8');
    if (sigBuf.length !== expBuf.length || !crypto.timingSafeEqual(sigBuf, expBuf)) {
      return null;
    }
    const decoded = JSON.parse(base64UrlDecode(payload)) as JwtPayload;
    if (!decoded.sub || !decoded.jti || !decoded.exp || decoded.exp < Math.floor(Date.now() / 1000)) {
      return null;
    }
    if (isTokenRevoked(decoded.jti)) {
      return null;
    }
    return decoded;
  } catch {
    return null;
  }
}

// Sliding-window in-memory rate limiter for auth endpoints
const rateLimitBuckets = new Map<string, number[]>();

export function createRateLimiter(maxRequests: number, windowMs: number) {
  return (req: Request, res: Response, next: NextFunction): void => {
    const clientIp = req.ip || req.socket.remoteAddress || 'unknown';
    const key = `${req.path}:${clientIp}`;
    const now = Date.now();
    const cutoff = now - windowMs;
    const timestamps = (rateLimitBuckets.get(key) || []).filter((ts) => ts > cutoff);

    if (timestamps.length >= maxRequests) {
      const retryAfterSec = Math.max(1, Math.ceil((timestamps[0] + windowMs - now) / 1000));
      res.setHeader('Retry-After', String(retryAfterSec));
      res.status(429).json({
        detail: `Too many authentication attempts. Please try again in ${retryAfterSec} seconds.`,
      });
      return;
    }

    timestamps.push(now);
    rateLimitBuckets.set(key, timestamps);
    next();
  };
}

export function requireAuth(req: AuthenticatedRequest, res: Response, next: NextFunction): void {
  const authHeader = req.headers.authorization;
  if (!authHeader || !authHeader.startsWith('Bearer ')) {
    res.status(401).json({ detail: 'Authentication required. Please sign in.' });
    return;
  }
  const token = authHeader.slice('Bearer '.length).trim();
  const payload = verifyAccessToken(token);
  if (!payload) {
    res.status(401).json({ detail: 'Session expired, revoked, or invalid access token. Please sign in again.' });
    return;
  }
  const user = getUserById(payload.sub);
  if (!user) {
    res.status(401).json({ detail: 'Account not found. Please sign in again.' });
    return;
  }
  // Always derive role from authoritative server DB record, never trusting client claims
  req.user = sanitizeUser(user);
  req.tokenPayload = payload;
  next();
}

export function requireRole(...allowedRoles: UserRole[]) {
  return (req: AuthenticatedRequest, res: Response, next: NextFunction): void => {
    if (!req.user) {
      res.status(401).json({ detail: 'Authentication required.' });
      return;
    }
    if (!allowedRoles.includes(req.user.role)) {
      res.status(403).json({ detail: 'You do not have the required role permissions for this resource.' });
      return;
    }
    next();
  };
}

export const requireAdmin = requireRole('admin');
export const requireStudent = requireRole('student');
