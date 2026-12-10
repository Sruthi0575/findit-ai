import 'dotenv/config';
import crypto from 'crypto';
import fs from 'fs';
import path from 'path';
import express, { type NextFunction, type Request, type Response } from 'express';
import multer from 'multer';
import { createServer as createViteServer } from 'vite';
import {
  createRateLimiter,
  hashPassword,
  requireAdmin,
  requireAuth,
  revokeAccessToken,
  sanitizeUser,
  signAccessToken,
  validatePasswordStrength,
  verifyConstantTimeSecret,
  verifyPassword,
  type AuthenticatedRequest,
} from './server/auth.ts';
import {
  addClaim,
  addItemReport,
  addNotification,
  createUser,
  deleteItemById,
  getItemById,
  getUserByEmail,
  hasAnyAdmin,
  readDb,
  UPLOADS_DIR,
  updateUserProfile,
  upsertMatches,
  writeDb,
} from './server/db.ts';
import {
  analyzeItemWithVisionAgent,
  evaluateOwnershipClaim,
  generateVerificationQuestions,
  runMultiAgentMatching,
} from './server/gemini.ts';
import type { ItemReport, MatchResult, OwnershipClaim, UserRecord } from './server/types.ts';

const PORT = Number(process.env.PORT || 3000);
const MAX_UPLOAD_BYTES = 5 * 1024 * 1024; // 5MB
const ALLOWED_MIME_TO_EXT: Record<string, string> = {
  'image/jpeg': '.jpg',
  'image/png': '.png',
  'image/webp': '.webp',
};

const VALID_CATEGORIES = new Set([
  'Electronics',
  'ID Cards & Keys',
  'Bags & Backpacks',
  'Books & Notes',
  'Clothing & Accessories',
  'Water Bottles & Gear',
  'Other',
]);

function hasValidImageMagicBytes(buffer: Buffer, mimeType: string): boolean {
  if (buffer.length < 12) return false;
  if (mimeType === 'image/jpeg') {
    return buffer[0] === 0xff && buffer[1] === 0xd8 && buffer[2] === 0xff;
  }
  if (mimeType === 'image/png') {
    return (
      buffer[0] === 0x89 &&
      buffer[1] === 0x50 &&
      buffer[2] === 0x4e &&
      buffer[3] === 0x47
    );
  }
  if (mimeType === 'image/webp') {
    return (
      buffer.subarray(0, 4).toString('ascii') === 'RIFF' &&
      buffer.subarray(8, 12).toString('ascii') === 'WEBP'
    );
  }
  return false;
}

function saveValidatedImage(file: Express.Multer.File): { imageUrl: string; imageMimeType: string } {
  const ext = ALLOWED_MIME_TO_EXT[file.mimetype];
  if (!ext) {
    throw new Error('Unsupported image format. Upload JPEG, PNG, or WebP.');
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    throw new Error('Image exceeds the 5 MB maximum upload size.');
  }
  if (!hasValidImageMagicBytes(file.buffer, file.mimetype)) {
    throw new Error('Uploaded file content does not match a valid JPEG, PNG, or WebP image.');
  }
  if (!fs.existsSync(UPLOADS_DIR)) {
    fs.mkdirSync(UPLOADS_DIR, { recursive: true });
  }
  const filename = `${crypto.randomUUID()}${ext}`;
  const destination = path.resolve(UPLOADS_DIR, filename);
  if (!destination.startsWith(UPLOADS_DIR + path.sep)) {
    throw new Error('Invalid upload path.');
  }
  fs.writeFileSync(destination, file.buffer);
  return { imageUrl: `/api/uploads/${filename}`, imageMimeType: file.mimetype };
}

function sanitizeItemForViewer(item: ItemReport, viewerId?: string, viewerRole?: string): Omit<ItemReport, 'hiddenDetail'> & { hiddenDetail?: string } {
  const isPrivileged = viewerRole === 'admin' || (viewerId && item.reportedBy === viewerId);
  if (isPrivileged) {
    return item;
  }
  const { hiddenDetail: _redacted, ...publicFields } = item;
  return publicFields;
}

function generateCode(prefix: string): string {
  const digits = crypto.randomInt(10000, 99999);
  return `${prefix}-${digits}`;
}

function cleanString(value: unknown, maxLen = 500): string {
  if (typeof value !== 'string') return '';
  return value.trim().slice(0, maxLen);
}

const upload = multer({
  storage: multer.memoryStorage(),
  limits: { fileSize: MAX_UPLOAD_BYTES },
});

async function startServer(): Promise<void> {
  const app = express();
  app.set('trust proxy', 1);
  app.use(express.json({ limit: '2mb' }));
  app.use((_req: Request, res: Response, next: NextFunction) => {
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Referrer-Policy', 'strict-origin-when-cross-origin');
    if (process.env.NODE_ENV === 'production') {
      res.setHeader('Strict-Transport-Security', 'max-age=31536000; includeSubDomains');
    }
    next();
  });

  const router = express.Router();

  // Liveness & readiness health checks
  router.get('/health', (_req: Request, res: Response) => {
    res.json({ status: 'ok', service: 'FindIt AI REST API' });
  });

  router.get('/health/ready', (_req: Request, res: Response) => {
    try {
      readDb();
      res.json({
        status: 'ready',
        service: 'FindIt AI REST API',
        database: 'connected',
        storageBackend: 'local',
      });
    } catch {
      res.status(503).json({
        status: 'not_ready',
        service: 'FindIt AI REST API',
        database: 'disconnected',
      });
    }
  });

  // Safe uploaded image serving with path traversal confinement
  router.get('/uploads/:filename', (req: Request, res: Response) => {
    const rawName = path.basename(String(req.params.filename || ''));
    if (!/^[a-f0-9-]+\.(jpg|png|webp)$/i.test(rawName)) {
      res.status(400).json({ detail: 'Invalid image identifier.' });
      return;
    }
    const resolved = path.resolve(UPLOADS_DIR, rawName);
    if (!resolved.startsWith(UPLOADS_DIR + path.sep) || !fs.existsSync(resolved)) {
      res.status(404).json({ detail: 'Image not found.' });
      return;
    }
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Cache-Control', 'private, max-age=3600');
    res.sendFile(resolved);
  });

  // ---------------------------------------------------------------------------
  // 1. AUTHENTICATION & ADMIN SETUP
  // ---------------------------------------------------------------------------

  const authRateLimiter = createRateLimiter(15, 60_000);

  router.get('/auth/admin-status', (_req: Request, res: Response) => {
    const passcodeConfigured = Boolean(process.env.ADMIN_PASSCODE && process.env.ADMIN_PASSCODE.trim().length > 0);
    const adminExists = hasAnyAdmin();
    res.json({
      adminExists,
      passcodeRequired: passcodeConfigured,
      canClaimInitialAdmin: !passcodeConfigured && !adminExists,
    });
  });

  router.post('/auth/register', authRateLimiter, (req: Request, res: Response) => {
    const fullName = cleanString(req.body?.fullName, 120);
    const email = cleanString(req.body?.email, 160).toLowerCase();
    const password = typeof req.body?.password === 'string' ? req.body.password : '';
    const campusId = cleanString(req.body?.campusId, 60);
    const department = cleanString(req.body?.department, 100);
    const phone = cleanString(req.body?.phone, 40);

    if (fullName.length < 2) {
      res.status(400).json({ detail: 'Full name must be at least 2 characters.' });
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      res.status(400).json({ detail: 'Please enter a valid campus email address.' });
      return;
    }
    const passwordError = validatePasswordStrength(password);
    if (passwordError) {
      res.status(400).json({ detail: passwordError });
      return;
    }
    if (getUserByEmail(email)) {
      res.status(409).json({ detail: 'An account with this email already exists.' });
      return;
    }

    // Role is strictly assigned server-side; client-supplied roles are ignored
    const user: UserRecord = {
      id: crypto.randomUUID(),
      fullName,
      email,
      passwordHash: hashPassword(password),
      role: 'student',
      campusId: campusId || `STU-${crypto.randomInt(100000, 999999)}`,
      department: department || 'General Studies',
      phone,
      createdAt: new Date().toISOString(),
    };
    createUser(user);

    const access_token = signAccessToken(user);
    res.status(201).json({
      access_token,
      token_type: 'bearer',
      user: sanitizeUser(user),
    });
  });

  router.post('/auth/admin-setup', authRateLimiter, (req: Request, res: Response) => {
    const fullName = cleanString(req.body?.fullName, 120);
    const email = cleanString(req.body?.email, 160).toLowerCase();
    const password = typeof req.body?.password === 'string' ? req.body.password : '';
    const passcode = typeof req.body?.adminPasscode === 'string' ? req.body.adminPasscode.trim() : '';
    const department = cleanString(req.body?.department, 100) || 'Campus Security & Operations';

    const envPasscode = (process.env.ADMIN_PASSCODE || '').trim();
    const adminExists = hasAnyAdmin();

    if (envPasscode.length > 0) {
      if (!passcode || !verifyConstantTimeSecret(passcode, envPasscode)) {
        res.status(403).json({ detail: 'Invalid campus administrator passcode.' });
        return;
      }
    } else if (adminExists) {
      res.status(403).json({
        detail: 'Initial administrator account is already claimed. Sign in with your administrator credentials or configure ADMIN_PASSCODE.',
      });
      return;
    }

    if (fullName.length < 2) {
      res.status(400).json({ detail: 'Administrator name must be at least 2 characters.' });
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      res.status(400).json({ detail: 'Please enter a valid email address.' });
      return;
    }
    const passwordError = validatePasswordStrength(password);
    if (passwordError) {
      res.status(400).json({ detail: passwordError });
      return;
    }
    if (getUserByEmail(email)) {
      res.status(409).json({ detail: 'An account with this email already exists.' });
      return;
    }

    const adminUser: UserRecord = {
      id: crypto.randomUUID(),
      fullName,
      email,
      passwordHash: hashPassword(password),
      role: 'admin',
      campusId: `ADM-${crypto.randomInt(1000, 9999)}`,
      department,
      phone: cleanString(req.body?.phone, 40),
      createdAt: new Date().toISOString(),
    };
    createUser(adminUser);

    const access_token = signAccessToken(adminUser);
    res.status(201).json({
      access_token,
      token_type: 'bearer',
      user: sanitizeUser(adminUser),
    });
  });

  function handleRoleLogin(req: Request, res: Response, requiredRole?: 'student' | 'admin'): void {
    const email = cleanString(req.body?.email, 160).toLowerCase();
    const password = typeof req.body?.password === 'string' ? req.body.password : '';

    if (!email || !password) {
      res.status(400).json({ detail: 'Email and password are required.' });
      return;
    }

    const user = getUserByEmail(email);
    if (!user || !verifyPassword(password, user.passwordHash)) {
      res.status(401).json({ detail: 'Invalid email or password.' });
      return;
    }

    if (requiredRole && user.role !== requiredRole) {
      res.status(403).json({
        detail:
          requiredRole === 'admin'
            ? 'This account does not have administrator privileges.'
            : 'Please use the Administrator Login portal for admin accounts.',
      });
      return;
    }

    const access_token = signAccessToken(user);
    res.json({
      access_token,
      token_type: 'bearer',
      user: sanitizeUser(user),
    });
  }

  router.post('/auth/login', authRateLimiter, (req: Request, res: Response) => {
    handleRoleLogin(req, res);
  });

  router.post('/auth/student/login', authRateLimiter, (req: Request, res: Response) => {
    handleRoleLogin(req, res, 'student');
  });

  router.post('/auth/admin/login', authRateLimiter, (req: Request, res: Response) => {
    handleRoleLogin(req, res, 'admin');
  });

  router.post('/auth/logout', requireAuth, (req: AuthenticatedRequest, res: Response) => {
    if (req.tokenPayload) {
      revokeAccessToken(req.tokenPayload.jti, req.tokenPayload.exp);
    }
    res.json({ message: 'Signed out successfully. Access token revoked.' });
  });

  router.get('/auth/me', requireAuth, (req: AuthenticatedRequest, res: Response) => {
    res.json({ user: req.user });
  });

  // ---------------------------------------------------------------------------
  // 2. USER PROFILE
  // ---------------------------------------------------------------------------

  router.get('/profile', requireAuth, (req: AuthenticatedRequest, res: Response) => {
    const db = readDb();
    const userId = req.user!.id;
    const myItems = db.items.filter((i) => i.reportedBy === userId);
    const myClaims = db.claims.filter((c) => c.claimantId === userId);
    res.json({
      user: req.user,
      stats: {
        reportsFiled: myItems.length,
        lostReports: myItems.filter((i) => i.type === 'lost').length,
        foundReports: myItems.filter((i) => i.type === 'found').length,
        claimsSubmitted: myClaims.length,
        itemsRecovered: myItems.filter((i) => i.status === 'recovered').length +
          myClaims.filter((c) => c.status === 'approved').length,
      },
    });
  });

  router.put('/profile', requireAuth, (req: AuthenticatedRequest, res: Response) => {
    const fullName = cleanString(req.body?.fullName, 120);
    const campusId = cleanString(req.body?.campusId, 60);
    const department = cleanString(req.body?.department, 100);
    const phone = cleanString(req.body?.phone, 40);

    if (fullName.length < 2) {
      res.status(400).json({ detail: 'Full name must be at least 2 characters.' });
      return;
    }

    const updated = updateUserProfile(req.user!.id, { fullName, campusId, department, phone });
    if (!updated) {
      res.status(404).json({ detail: 'User not found.' });
      return;
    }

    res.json({ user: sanitizeUser(updated) });
  });

  // ---------------------------------------------------------------------------
  // 3. LOST & FOUND ITEM REPORTS
  // ---------------------------------------------------------------------------

  async function handleCreateReport(
    req: AuthenticatedRequest,
    res: Response,
    itemType: 'lost' | 'found'
  ): Promise<void> {
    try {
      const itemName = cleanString(req.body?.itemName, 140);
      const description = cleanString(req.body?.description, 1500);
      const category = cleanString(req.body?.category, 80);
      const date = cleanString(req.body?.date, 30);
      const time = cleanString(req.body?.time, 30);
      const location = cleanString(req.body?.location, 160);
      const dropoffLocation = cleanString(req.body?.dropoffLocation, 160);
      const hiddenDetail = cleanString(req.body?.hiddenDetail, 400);

      if (itemName.length < 2) {
        res.status(400).json({ detail: 'Item name is required.' });
        return;
      }
      if (description.length < 10) {
        res.status(400).json({ detail: 'Please provide a description of at least 10 characters.' });
        return;
      }
      if (!VALID_CATEGORIES.has(category)) {
        res.status(400).json({ detail: 'Please select a valid item category.' });
        return;
      }
      if (!date || !time || !location) {
        res.status(400).json({ detail: 'Date, time, and campus location are required.' });
        return;
      }

      let imageUrl: string | null = null;
      let imageMimeType: string | null = null;
      if (req.file) {
        const saved = saveValidatedImage(req.file);
        imageUrl = saved.imageUrl;
        imageMimeType = saved.imageMimeType;
      }

      let visualIntelligence = null;
      let aiWarning: string | null = null;
      try {
        visualIntelligence = await analyzeItemWithVisionAgent(
          { itemName, description, category, location },
          req.file?.buffer,
          imageMimeType
        );
      } catch (err) {
        aiWarning = err instanceof Error ? err.message : 'Image intelligence analysis could not complete.';
      }

      const now = new Date().toISOString();
      const newItem: ItemReport = {
        id: crypto.randomUUID(),
        reportCode: generateCode(itemType === 'lost' ? 'LST' : 'FND'),
        type: itemType,
        itemName,
        description,
        category,
        date,
        time,
        location,
        dropoffLocation: itemType === 'found' ? dropoffLocation || 'Campus Security Desk' : undefined,
        hiddenDetail: hiddenDetail || undefined,
        imageUrl,
        imageMimeType,
        status: 'open',
        reportedBy: req.user!.id,
        reporterName: req.user!.fullName,
        reporterEmail: req.user!.email,
        visualIntelligence,
        createdAt: now,
        updatedAt: now,
      };

      addItemReport(newItem);

      addNotification({
        id: crypto.randomUUID(),
        userId: req.user!.id,
        type: 'report_created',
        title: `${itemType === 'lost' ? 'Lost' : 'Found'} report filed (${newItem.reportCode})`,
        message: `"${newItem.itemName}" at ${newItem.location} has been indexed for AI matching.`,
        link: '/my-reports',
        isRead: false,
        createdAt: now,
      });

      // Automatically trigger Multi-Agent Matching against opposite-type open items
      const db = readDb();
      const oppositeType = itemType === 'lost' ? 'found' : 'lost';
      const candidates = db.items.filter(
        (candidate) => candidate.type === oppositeType && candidate.status !== 'recovered'
      );

      let matchesFound: MatchResult[] = [];
      if (candidates.length > 0) {
        try {
          const evaluations = await runMultiAgentMatching(newItem, candidates);
          const toPersist: MatchResult[] = evaluations.map((ev) => ({
            id: crypto.randomUUID(),
            lostItemId: itemType === 'lost' ? newItem.id : ev.candidateId,
            foundItemId: itemType === 'found' ? newItem.id : ev.candidateId,
            matchPercentage: ev.matchPercentage,
            visualScore: ev.visualScore,
            contextScore: ev.contextScore,
            matchedAttributes: ev.matchedAttributes,
            agentReasoning: ev.agentReasoning,
            status: 'suggested',
            createdAt: new Date().toISOString(),
          }));

          if (toPersist.length > 0) {
            matchesFound = upsertMatches(toPersist);
            const currentDb = readDb();
            for (const m of matchesFound) {
              const lostRef = currentDb.items.find((i) => i.id === m.lostItemId);
              const foundRef = currentDb.items.find((i) => i.id === m.foundItemId);
              if (lostRef && lostRef.status === 'open') lostRef.status = 'matched';
              if (foundRef && foundRef.status === 'open') foundRef.status = 'matched';

              if (lostRef) {
                addNotification({
                  id: crypto.randomUUID(),
                  userId: lostRef.reportedBy,
                  type: 'match_found',
                  title: `AI Match Found (${m.matchPercentage}%)`,
                  message: `Potential match detected between "${lostRef.itemName}" and "${foundRef?.itemName || 'Found item'}".`,
                  link: `/verify/${m.id}`,
                  isRead: false,
                  createdAt: new Date().toISOString(),
                });
              }
            }
            writeDb(currentDb);
          }
        } catch (err) {
          aiWarning = aiWarning || (err instanceof Error ? err.message : 'Automated matching scan encountered an error.');
        }
      }

      res.status(201).json({
        item: newItem,
        matchesFoundCount: matchesFound.length,
        aiWarning,
      });
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to create report.';
      res.status(400).json({ detail: message });
    }
  }

  router.post('/items/lost', requireAuth, upload.single('image'), (req: AuthenticatedRequest, res: Response) => {
    void handleCreateReport(req, res, 'lost');
  });

  router.post('/items/found', requireAuth, upload.single('image'), (req: AuthenticatedRequest, res: Response) => {
    void handleCreateReport(req, res, 'found');
  });

  router.get('/items', requireAuth, (req: AuthenticatedRequest, res: Response) => {
    const db = readDb();
    const typeFilter = cleanString(req.query.type, 20);
    const categoryFilter = cleanString(req.query.category, 80);
    const statusFilter = cleanString(req.query.status, 30);
    const search = cleanString(req.query.search, 120).toLowerCase();
    const sort = cleanString(req.query.sort, 30) || 'newest';

    let items = [...db.items];
    if (typeFilter === 'lost' || typeFilter === 'found') {
      items = items.filter((i) => i.type === typeFilter);
    }
    if (categoryFilter && categoryFilter !== 'all') {
      items = items.filter((i) => i.category === categoryFilter);
    }
    if (statusFilter && statusFilter !== 'all') {
      items = items.filter((i) => i.status === statusFilter);
    }
    if (search) {
      items = items.filter(
        (i) =>
          i.itemName.toLowerCase().includes(search) ||
          i.description.toLowerCase().includes(search) ||
          i.location.toLowerCase().includes(search) ||
          i.category.toLowerCase().includes(search) ||
          i.reportCode.toLowerCase().includes(search)
      );
    }

    if (sort === 'oldest') {
      items.sort((a, b) => a.createdAt.localeCompare(b.createdAt));
    } else if (sort === 'name') {
      items.sort((a, b) => a.itemName.localeCompare(b.itemName));
    } else {
      items.sort((a, b) => b.createdAt.localeCompare(a.createdAt));
    }

    const sanitized = items.map((item) => sanitizeItemForViewer(item, req.user!.id, req.user!.role));
    res.json({
      items: sanitized,
      summary: {
        totalLost: db.items.filter((i) => i.type === 'lost').length,
        totalFound: db.items.filter((i) => i.type === 'found').length,
        activeMatches: db.matches.filter((m) => m.status !== 'dismissed' && m.status !== 'resolved').length,
        recoveredCount: db.items.filter((i) => i.status === 'recovered').length,
      },
    });
  });

  router.get('/items/my-reports', requireAuth, (req: AuthenticatedRequest, res: Response) => {
    const db = readDb();
    const myItems = db.items
      .filter((i) => i.reportedBy === req.user!.id)
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt));

    const myClaims = db.claims
      .filter((c) => c.claimantId === req.user!.id)
      .map((claim) => ({
        ...claim,
        lostItem: db.items.find((i) => i.id === claim.lostItemId) || null,
        foundItem: (() => {
          const f = db.items.find((i) => i.id === claim.foundItemId);
          return f ? sanitizeItemForViewer(f, req.user!.id, req.user!.role) : null;
        })(),
      }))
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt));

    res.json({ items: myItems, claims: myClaims });
  });

  router.delete('/items/:id', requireAuth, (req: AuthenticatedRequest, res: Response) => {
    const id = cleanString(req.params.id, 80);
    const item = getItemById(id);
    if (!item) {
      res.status(404).json({ detail: 'Item report not found.' });
      return;
    }
    if (item.reportedBy !== req.user!.id && req.user!.role !== 'admin') {
      res.status(403).json({ detail: 'You do not have permission to delete this report.' });
      return;
    }
    deleteItemById(id);
    res.json({ message: 'Report deleted successfully.' });
  });

  // ---------------------------------------------------------------------------
  // 4. AI MATCHING ENGINE
  // ---------------------------------------------------------------------------

  router.get('/matches', requireAuth, (req: AuthenticatedRequest, res: Response) => {
    const db = readDb();
    const minConfidence = Number(req.query.minConfidence || 0);
    const enriched = db.matches
      .filter((m) => m.matchPercentage >= minConfidence)
      .map((match) => {
        const lostItem = db.items.find((i) => i.id === match.lostItemId);
        const foundItem = db.items.find((i) => i.id === match.foundItemId);
        if (!lostItem || !foundItem) return null;
        const existingClaim = db.claims.find(
          (c) => c.matchId === match.id && (c.claimantId === req.user!.id || req.user!.role === 'admin')
        );
        return {
          ...match,
          lostItem: sanitizeItemForViewer(lostItem, req.user!.id, req.user!.role),
          foundItem: sanitizeItemForViewer(foundItem, req.user!.id, req.user!.role),
          claimId: existingClaim?.id || null,
          claimStatus: existingClaim?.status || null,
        };
      })
      .filter((entry): entry is NonNullable<typeof entry> => entry !== null)
      .sort((a, b) => b.matchPercentage - a.matchPercentage);

    res.json({ matches: enriched });
  });

  router.post('/matches/run', requireAuth, async (req: AuthenticatedRequest, res: Response) => {
    try {
      const db = readDb();
      const targetItemId = cleanString(req.body?.itemId, 80);
      const lostItems = db.items.filter((i) => i.type === 'lost' && i.status !== 'recovered');
      const foundItems = db.items.filter((i) => i.type === 'found' && i.status !== 'recovered');

      if (lostItems.length === 0 || foundItems.length === 0) {
        res.json({
          matchesCreated: 0,
          message: 'Both lost and found reports are required to run AI cross-matching.',
        });
        return;
      }

      const itemsToScan = targetItemId
        ? lostItems.filter((i) => i.id === targetItemId)
        : lostItems.slice(0, 6);

      if (itemsToScan.length === 0) {
        res.status(404).json({ detail: 'Target item not found for matching.' });
        return;
      }

      const persisted: MatchResult[] = [];
      for (const lostItem of itemsToScan) {
        const evaluations = await runMultiAgentMatching(lostItem, foundItems);
        const batch: MatchResult[] = evaluations.map((ev) => ({
          id: crypto.randomUUID(),
          lostItemId: lostItem.id,
          foundItemId: ev.candidateId,
          matchPercentage: ev.matchPercentage,
          visualScore: ev.visualScore,
          contextScore: ev.contextScore,
          matchedAttributes: ev.matchedAttributes,
          agentReasoning: ev.agentReasoning,
          status: 'suggested',
          createdAt: new Date().toISOString(),
        }));
        if (batch.length > 0) {
          const saved = upsertMatches(batch);
          persisted.push(...saved);
        }
      }

      const updatedDb = readDb();
      for (const m of persisted) {
        const lostRef = updatedDb.items.find((i) => i.id === m.lostItemId);
        const foundRef = updatedDb.items.find((i) => i.id === m.foundItemId);
        if (lostRef && lostRef.status === 'open') lostRef.status = 'matched';
        if (foundRef && foundRef.status === 'open') foundRef.status = 'matched';
      }
      writeDb(updatedDb);

      res.json({
        matchesCreated: persisted.length,
        message:
          persisted.length > 0
            ? `Multi-agent scan identified ${persisted.length} candidate match${persisted.length === 1 ? '' : 'es'}.`
            : 'Scan completed. No high-confidence matches detected yet.',
      });
    } catch (err) {
      const message = err instanceof Error ? err.message : 'AI matching scan failed.';
      res.status(502).json({ detail: message });
    }
  });

  // ---------------------------------------------------------------------------
  // 5. OWNERSHIP VERIFICATION & CLAIMS
  // ---------------------------------------------------------------------------

  router.post('/claims/initiate', requireAuth, async (req: AuthenticatedRequest, res: Response) => {
    try {
      const matchId = cleanString(req.body?.matchId, 80);
      const db = readDb();
      const match = db.matches.find((m) => m.id === matchId);
      if (!match) {
        res.status(404).json({ detail: 'Match record not found.' });
        return;
      }

      const lostItem = db.items.find((i) => i.id === match.lostItemId);
      const foundItem = db.items.find((i) => i.id === match.foundItemId);
      if (!lostItem || !foundItem) {
        res.status(404).json({ detail: 'Associated lost or found item no longer exists.' });
        return;
      }

      const existing = db.claims.find(
        (c) => c.matchId === matchId && c.claimantId === req.user!.id
      );
      if (existing) {
        res.json({
          claim: existing,
          lostItem: sanitizeItemForViewer(lostItem, req.user!.id, req.user!.role),
          foundItem: sanitizeItemForViewer(foundItem, req.user!.id, req.user!.role),
          match,
        });
        return;
      }

      const questionStrings = await generateVerificationQuestions(lostItem, foundItem);
      const now = new Date().toISOString();
      const claim: OwnershipClaim = {
        id: crypto.randomUUID(),
        claimCode: generateCode('CLM'),
        matchId: match.id,
        lostItemId: lostItem.id,
        foundItemId: foundItem.id,
        claimantId: req.user!.id,
        claimantName: req.user!.fullName,
        claimantEmail: req.user!.email,
        questions: questionStrings.map((q) => ({
          id: crypto.randomUUID(),
          question: q,
          answer: '',
        })),
        aiConfidence: null,
        aiAssessment: null,
        status: 'awaiting_answers',
        adminNote: null,
        reviewedBy: null,
        reviewedAt: null,
        createdAt: now,
        updatedAt: now,
      };

      addClaim(claim);
      match.status = 'claim_initiated';
      writeDb(readDb());

      res.status(201).json({
        claim,
        lostItem: sanitizeItemForViewer(lostItem, req.user!.id, req.user!.role),
        foundItem: sanitizeItemForViewer(foundItem, req.user!.id, req.user!.role),
        match,
      });
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Unable to generate ownership verification questions.';
      res.status(502).json({ detail: message });
    }
  });

  router.post('/claims/:claimId/verify', requireAuth, async (req: AuthenticatedRequest, res: Response) => {
    try {
      const claimId = cleanString(req.params.claimId, 80);
      const answers = Array.isArray(req.body?.answers) ? req.body.answers : [];
      const db = readDb();
      const claim = db.claims.find((c) => c.id === claimId);
      if (!claim) {
        res.status(404).json({ detail: 'Claim not found.' });
        return;
      }
      if (claim.claimantId !== req.user!.id && req.user!.role !== 'admin') {
        res.status(403).json({ detail: 'You are not authorized to submit answers for this claim.' });
        return;
      }

      const answerMap = new Map<string, string>();
      for (const entry of answers) {
        if (entry && typeof entry.id === 'string' && typeof entry.answer === 'string') {
          answerMap.set(entry.id, cleanString(entry.answer, 600));
        }
      }

      for (const q of claim.questions) {
        const provided = answerMap.get(q.id) || '';
        if (provided.length < 2) {
          res.status(400).json({ detail: 'Please answer every ownership verification question thoroughly.' });
          return;
        }
        q.answer = provided;
      }

      const lostItem = db.items.find((i) => i.id === claim.lostItemId);
      const foundItem = db.items.find((i) => i.id === claim.foundItemId);
      if (!lostItem || !foundItem) {
        res.status(404).json({ detail: 'Associated items could not be located.' });
        return;
      }

      const evaluation = await evaluateOwnershipClaim(lostItem, foundItem, claim.questions);
      claim.aiConfidence = evaluation.confidence;
      claim.aiAssessment = evaluation.assessment;
      claim.status = 'pending_review';
      claim.updatedAt = new Date().toISOString();

      lostItem.status = 'claim_pending';
      foundItem.status = 'claim_pending';
      writeDb(db);

      addNotification({
        id: crypto.randomUUID(),
        userId: req.user!.id,
        type: 'claim_submitted',
        title: `Verification submitted (${claim.claimCode})`,
        message: `Your ownership responses for "${foundItem.itemName}" are queued for campus admin review.`,
        link: '/my-reports',
        isRead: false,
        createdAt: new Date().toISOString(),
      });

      const admins = db.users.filter((u) => u.role === 'admin');
      for (const admin of admins) {
        addNotification({
          id: crypto.randomUUID(),
          userId: admin.id,
          type: 'claim_submitted',
          title: `New Claim Ready for Review (${claim.claimCode})`,
          message: `${req.user!.fullName} submitted verification for "${foundItem.itemName}" (AI confidence: ${evaluation.confidence}%).`,
          link: '/admin',
          isRead: false,
          createdAt: new Date().toISOString(),
        });
      }

      res.json({ claim });
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Verification evaluation failed.';
      res.status(502).json({ detail: message });
    }
  });

  // ---------------------------------------------------------------------------
  // 6. NOTIFICATIONS
  // ---------------------------------------------------------------------------

  router.get('/notifications', requireAuth, (req: AuthenticatedRequest, res: Response) => {
    const db = readDb();
    const notifications = db.notifications
      .filter((n) => n.userId === req.user!.id)
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt));
    res.json({
      notifications,
      unreadCount: notifications.filter((n) => !n.isRead).length,
    });
  });

  router.patch('/notifications/:id/read', requireAuth, (req: AuthenticatedRequest, res: Response) => {
    const db = readDb();
    const target = db.notifications.find(
      (n) => n.id === req.params.id && n.userId === req.user!.id
    );
    if (!target) {
      res.status(404).json({ detail: 'Notification not found.' });
      return;
    }
    target.isRead = true;
    writeDb(db);
    res.json({ notification: target });
  });

  router.patch('/notifications/read-all', requireAuth, (req: AuthenticatedRequest, res: Response) => {
    const db = readDb();
    for (const n of db.notifications) {
      if (n.userId === req.user!.id) {
        n.isRead = true;
      }
    }
    writeDb(db);
    res.json({ message: 'All notifications marked as read.' });
  });

  // ---------------------------------------------------------------------------
  // 7. ADMIN DASHBOARD, CLAIM REVIEW & RECOVERED REGISTRY
  // ---------------------------------------------------------------------------

  router.get('/admin/stats', requireAuth, requireAdmin, (_req: AuthenticatedRequest, res: Response) => {
    const db = readDb();
    const totalLost = db.items.filter((i) => i.type === 'lost').length;
    const totalFound = db.items.filter((i) => i.type === 'found').length;
    const recoveredItems = db.items.filter((i) => i.status === 'recovered').length;
    const pendingClaims = db.claims.filter((c) => c.status === 'pending_review').length;
    const totalReports = db.items.length;
    const recoveryRate = totalReports > 0 ? Math.round((recoveredItems / totalReports) * 100) : 0;

    res.json({
      stats: {
        totalReports,
        totalLost,
        totalFound,
        pendingClaims,
        recoveredItems,
        recoveryRate,
        totalUsers: db.users.length,
        activeMatches: db.matches.length,
      },
    });
  });

  router.get('/admin/claims', requireAuth, requireAdmin, (_req: AuthenticatedRequest, res: Response) => {
    const db = readDb();
    const claims = db.claims
      .map((claim) => ({
        ...claim,
        lostItem: db.items.find((i) => i.id === claim.lostItemId) || null,
        foundItem: db.items.find((i) => i.id === claim.foundItemId) || null,
        match: db.matches.find((m) => m.id === claim.matchId) || null,
      }))
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt));
    res.json({ claims });
  });

  router.patch('/admin/claims/:id/decision', requireAuth, requireAdmin, (req: AuthenticatedRequest, res: Response) => {
    const decision = cleanString(req.body?.decision, 20);
    const adminNote = cleanString(req.body?.adminNote, 500);
    if (decision !== 'approved' && decision !== 'rejected') {
      res.status(400).json({ detail: 'Decision must be either "approved" or "rejected".' });
      return;
    }

    const db = readDb();
    const claim = db.claims.find((c) => c.id === req.params.id);
    if (!claim) {
      res.status(404).json({ detail: 'Claim record not found.' });
      return;
    }

    const now = new Date().toISOString();
    claim.status = decision;
    claim.adminNote = adminNote || null;
    claim.reviewedBy = req.user!.fullName;
    claim.reviewedAt = now;
    claim.updatedAt = now;

    const lostItem = db.items.find((i) => i.id === claim.lostItemId);
    const foundItem = db.items.find((i) => i.id === claim.foundItemId);
    const match = db.matches.find((m) => m.id === claim.matchId);

    if (decision === 'approved') {
      if (lostItem) {
        lostItem.status = 'recovered';
        lostItem.updatedAt = now;
      }
      if (foundItem) {
        foundItem.status = 'recovered';
        foundItem.updatedAt = now;
      }
      if (match) {
        match.status = 'resolved';
      }
    } else {
      if (lostItem && lostItem.status === 'claim_pending') lostItem.status = 'matched';
      if (foundItem && foundItem.status === 'claim_pending') foundItem.status = 'matched';
      if (match) match.status = 'suggested';
    }

    writeDb(db);

    addNotification({
      id: crypto.randomUUID(),
      userId: claim.claimantId,
      type: decision === 'approved' ? 'claim_approved' : 'claim_rejected',
      title:
        decision === 'approved'
          ? `Ownership Approved (${claim.claimCode})`
          : `Claim Not Approved (${claim.claimCode})`,
      message:
        decision === 'approved'
          ? `Your claim for "${foundItem?.itemName || 'item'}" was approved. Pick up at ${foundItem?.dropoffLocation || 'Campus Security Desk'}.${adminNote ? ` Note: ${adminNote}` : ''}`
          : `Your claim for "${foundItem?.itemName || 'item'}" was declined by campus administration.${adminNote ? ` Note: ${adminNote}` : ''}`,
      link: '/my-reports',
      isRead: false,
      createdAt: now,
    });

    res.json({ claim });
  });

  router.patch('/admin/items/:id/recover', requireAuth, requireAdmin, (req: AuthenticatedRequest, res: Response) => {
    const db = readDb();
    const item = db.items.find((i) => i.id === req.params.id);
    if (!item) {
      res.status(404).json({ detail: 'Item report not found.' });
      return;
    }
    item.status = 'recovered';
    item.updatedAt = new Date().toISOString();
    writeDb(db);
    res.json({ item });
  });

  router.get('/admin/recovered', requireAuth, requireAdmin, (_req: AuthenticatedRequest, res: Response) => {
    const db = readDb();
    const recoveredItems = db.items
      .filter((i) => i.status === 'recovered')
      .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
    res.json({ items: recoveredItems });
  });

  // Multer & global API error handler
  router.use((err: Error, _req: Request, res: Response, _next: NextFunction) => {
    if (err instanceof multer.MulterError) {
      res.status(400).json({ detail: `Upload error: ${err.message}` });
      return;
    }
    res.status(500).json({ detail: err.message || 'Internal server error.' });
  });

  app.use('/api', router);

  // Vite dev middleware vs static production build
  if (process.env.NODE_ENV !== 'production') {
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  } else {
    const distPath = path.resolve(process.cwd(), 'dist');
    app.use(express.static(distPath));
    app.get('*', (_req: Request, res: Response) => {
      res.sendFile(path.join(distPath, 'index.html'));
    });
  }

  app.listen(PORT, '0.0.0.0', () => {
    console.log(`FindIt AI server running on http://0.0.0.0:${PORT}`);
  });
}

startServer().catch((err) => {
  console.error('Failed to start FindIt AI server:', err);
  process.exit(1);
});
