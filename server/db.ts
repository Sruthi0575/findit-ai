import fs from 'fs';
import path from 'path';
import type {
  DatabaseSchema,
  ItemReport,
  MatchResult,
  NotificationItem,
  OwnershipClaim,
  UserRecord,
} from './types.ts';

export const DATA_DIR = path.resolve(process.cwd(), 'data');
export const UPLOADS_DIR = path.resolve(DATA_DIR, 'uploads');
const DB_FILE = path.resolve(DATA_DIR, 'findit-db.json');

const EMPTY_DB: DatabaseSchema = {
  users: [],
  items: [],
  matches: [],
  claims: [],
  notifications: [],
  revokedTokens: [],
};

function ensureStorageDirs(): void {
  if (!fs.existsSync(DATA_DIR)) {
    fs.mkdirSync(DATA_DIR, { recursive: true });
  }
  if (!fs.existsSync(UPLOADS_DIR)) {
    fs.mkdirSync(UPLOADS_DIR, { recursive: true });
  }
}

let cache: DatabaseSchema | null = null;

export function readDb(): DatabaseSchema {
  if (cache) return cache;
  ensureStorageDirs();
  if (!fs.existsSync(DB_FILE)) {
    cache = structuredClone(EMPTY_DB);
    writeDb(cache);
    return cache;
  }
  try {
    const raw = fs.readFileSync(DB_FILE, 'utf8');
    const parsed = JSON.parse(raw) as Partial<DatabaseSchema>;
    cache = {
      users: Array.isArray(parsed.users) ? parsed.users : [],
      items: Array.isArray(parsed.items) ? parsed.items : [],
      matches: Array.isArray(parsed.matches) ? parsed.matches : [],
      claims: Array.isArray(parsed.claims) ? parsed.claims : [],
      notifications: Array.isArray(parsed.notifications) ? parsed.notifications : [],
      revokedTokens: Array.isArray(parsed.revokedTokens) ? parsed.revokedTokens : [],
    };
    return cache;
  } catch {
    cache = structuredClone(EMPTY_DB);
    writeDb(cache);
    return cache;
  }
}

export function writeDb(data: DatabaseSchema): void {
  ensureStorageDirs();
  cache = data;
  const tmpFile = `${DB_FILE}.tmp`;
  fs.writeFileSync(tmpFile, JSON.stringify(data, null, 2), 'utf8');
  fs.renameSync(tmpFile, DB_FILE);
}

export function getUserById(id: string): UserRecord | undefined {
  return readDb().users.find((u) => u.id === id);
}

export function getUserByEmail(email: string): UserRecord | undefined {
  const normalized = email.trim().toLowerCase();
  return readDb().users.find((u) => u.email.toLowerCase() === normalized);
}

export function hasAnyAdmin(): boolean {
  return readDb().users.some((u) => u.role === 'admin');
}

export function createUser(user: UserRecord): UserRecord {
  const db = readDb();
  db.users.push(user);
  writeDb(db);
  return user;
}

export function updateUserProfile(
  userId: string,
  updates: Partial<Pick<UserRecord, 'fullName' | 'campusId' | 'department' | 'phone'>>
): UserRecord | null {
  const db = readDb();
  const user = db.users.find((u) => u.id === userId);
  if (!user) return null;
  if (typeof updates.fullName === 'string') user.fullName = updates.fullName;
  if (typeof updates.campusId === 'string') user.campusId = updates.campusId;
  if (typeof updates.department === 'string') user.department = updates.department;
  if (typeof updates.phone === 'string') user.phone = updates.phone;
  writeDb(db);
  return user;
}

export function addItemReport(item: ItemReport): ItemReport {
  const db = readDb();
  db.items.unshift(item);
  writeDb(db);
  return item;
}

export function getItemById(id: string): ItemReport | undefined {
  return readDb().items.find((item) => item.id === id);
}

export function deleteItemById(id: string): boolean {
  const db = readDb();
  const idx = db.items.findIndex((item) => item.id === id);
  if (idx === -1) return false;
  db.items.splice(idx, 1);
  db.matches = db.matches.filter((m) => m.lostItemId !== id && m.foundItemId !== id);
  db.claims = db.claims.filter((c) => c.lostItemId !== id && c.foundItemId !== id);
  writeDb(db);
  return true;
}

export function upsertMatches(newMatches: MatchResult[]): MatchResult[] {
  const db = readDb();
  const saved: MatchResult[] = [];
  for (const candidate of newMatches) {
    const existing = db.matches.find(
      (m) => m.lostItemId === candidate.lostItemId && m.foundItemId === candidate.foundItemId
    );
    if (existing) {
      existing.matchPercentage = candidate.matchPercentage;
      existing.visualScore = candidate.visualScore;
      existing.contextScore = candidate.contextScore;
      existing.matchedAttributes = candidate.matchedAttributes;
      existing.agentReasoning = candidate.agentReasoning;
      saved.push(existing);
    } else {
      db.matches.unshift(candidate);
      saved.push(candidate);
    }
  }
  writeDb(db);
  return saved;
}

export function addClaim(claim: OwnershipClaim): OwnershipClaim {
  const db = readDb();
  db.claims.unshift(claim);
  writeDb(db);
  return claim;
}

export function addNotification(notification: NotificationItem): NotificationItem {
  const db = readDb();
  db.notifications.unshift(notification);
  writeDb(db);
  return notification;
}
