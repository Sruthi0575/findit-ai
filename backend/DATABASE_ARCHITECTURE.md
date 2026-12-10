# FindIt AI — MongoDB Atlas Database Architecture

Complete database design and Motor/FastAPI integration reference for **FindIt AI**.

---

## 1. Collections & Logical ObjectId Relationships

```text
users (_id)
 ├── 1:N ──▶ items (userId -> users._id)
 ├── 1:N ──▶ claims (userId -> users._id)
 ├── 1:N ──▶ notifications (userId -> users._id)
 └── 1:N ──▶ recovery_records (verifiedOwnerId -> users._id, adminId -> users._id)

items (_id)
 ├── 1:N ──▶ matches (lostItemId -> items._id, foundItemId -> items._id)
 └── 1:1 ──▶ recovery_records (itemId -> items._id)

matches (_id)
 └── 1:N ──▶ claims (matchId -> matches._id)
```

All 6 collections enforce MongoDB `$jsonSchema` validation rules defined in `app/db/schemas.py` and applied automatically on FastAPI startup in `app/db/mongodb.py`. Complete sample documents live in `app/db/sample_documents.json`.

---

## 2. Embedding vs. Referencing Decisions

| Relationship | Strategy | Architectural Rationale |
| :--- | :--- | :--- |
| `items.visualIntelligence` & `imageEmbedding` / `textEmbedding` | **Embedded** inside `items` | Always read/written together with the item during ingestion and vector search; strictly 1:1 bounded size. Large embedding arrays are excluded from UI list projections (`{"imageEmbedding": 0, "textEmbedding": 0}`) to keep feed queries lightweight. |
| `claims.questions` (verification Q&A pairs) | **Embedded** array (max 3 items) inside `claims` | Bounded cardinality (3 questions per claim), atomically created and evaluated together during verification. Eliminates extra joins when rendering the Admin Review Queue. |
| `users` ↔ `items` | **Referenced** via `items.userId` (`ObjectId`) | Unbounded 1:N growth (students and campus staff file many reports over multiple semesters). Lightweight display snapshots (`reporterName`, `reporterEmail`) avoid `$lookup` on high-traffic feed views while `userId` preserves strict ownership checks. |
| `items` ↔ `matches` | **Referenced** via `lostItemId` & `foundItemId` (`ObjectId`) | Many-to-many relationship between lost and found reports. Referencing enables a unique compound index `(lostItemId, foundItemId)` to guarantee zero duplicate match pairs. |
| `matches` ↔ `claims` | **Referenced** via `claims.matchId` (`ObjectId`) | Multiple students may mistakenly attempt to claim the same matched found item; referencing keeps `matches` immutable in size and allows a unique `(matchId, userId)` index preventing duplicate claims per user. |
| `users` ↔ `notifications` | **Referenced** via `notifications.userId` (`ObjectId`) | High-volume, append-only alert stream that would cause document bloat and frequent rewrites if embedded inside `users`. |
| `items` / `users` ↔ `recovery_records` | **Referenced** via `itemId`, `verifiedOwnerId`, `adminId` (`ObjectId`) | Immutable compliance & custody audit trail linking the recovered item, verified owner, and releasing administrator. Enforces `1:1` uniqueness on `itemId`. |

---

## 3. Indexing Strategy

Defined programmatically in `app/db/mongodb.py`:

- **Unique Indexes (Data Integrity & Duplicate Prevention)**:
  - `users`: `{ email: 1 }` (`unique: true`) — prevents duplicate accounts.
  - `items`: `{ reportCode: 1 }` (`unique: true`) — guarantees unique human-readable codes (`LST-xxxxx` / `FND-xxxxx`).
  - `matches`: `{ lostItemId: 1, foundItemId: 1 }` (`unique: true`) — prevents duplicate AI matching pairs at the storage layer (paired with atomic `find_one_and_update(..., upsert=True)`).
  - `claims`: `{ claimCode: 1 }` (`unique: true`) and `{ matchId: 1, userId: 1 }` (`unique: true`) — prevents a user from opening duplicate claims for the same match.
  - `recovery_records`: `{ recoveryCode: 1 }` (`unique: true`) and `{ itemId: 1 }` (`unique: true`) — ensures an item cannot be handed over twice.
- **Query & Search Indexes**:
  - `items`: Compound `{ type: 1, status: 1, category: 1, createdAt: -1 }` for dashboard filters; `{ location: 1, date: -1 }` for spatial/temporal matching; weighted **Text Index** (`itemName: 10, location: 5, category: 3, description: 2`) for campus keyword search.
  - `matches`: `{ overallMatchScore: -1, status: 1 }` for top-confidence sorting.
  - `claims`: `{ adminReviewStatus: 1, createdAt: -1 }` for the Admin pending review queue.
  - `notifications`: `{ userId: 1, isRead: 1, createdAt: -1 }` for unread badge counts and inbox pagination.
- **MongoDB Atlas Vector Search (`app/db/schemas.py` → `ATLAS_VECTOR_SEARCH_INDEX`)**:
  - Cosine similarity vector index on `items.imageEmbedding` (768 dims) and `items.textEmbedding` (768 dims) with pre-filter fields on `type`, `category`, and `status`.

---

## 4. CRUD Integration (`app/db/repositories.py`)

All 6 repositories (`UserRepository`, `ItemRepository`, `MatchRepository`, `ClaimRepository`, `NotificationRepository`, `RecoveryRecordRepository`) use Motor async cursors, strict `ObjectId` parsing (`parse_object_id`), projection redaction (`imageEmbedding`/`textEmbedding` omitted on list views; `hiddenDetail` stripped for non-owners/non-admins), and `$lookup` aggregation pipelines for enriched recovery records.

---

## 5. MongoDB Atlas Backup & Security Practices

1. **Authentication & Least-Privilege RBAC**:
   - Use **SCRAM-SHA-256** (or X.509 / AWS IAM) credentials stored exclusively in environment variables (`MONGODB_URI` in `.env`, never committed to source control).
   - Assign the FastAPI runtime a scoped Atlas custom role with `readWrite` strictly on the `findit_ai` database—never `atlasAdmin` or cluster-wide root privileges.
2. **Network Isolation & Transport Encryption**:
   - Use `mongodb+srv://` with mandatory **TLS 1.3** in transit and `ServerApi("1")` (configured automatically in `app/db/mongodb.py`).
   - Restrict Atlas Network Access via **VPC Peering / AWS PrivateLink / GCP Private Service Connect** or strict static egress IP allowlists (never leave `0.0.0.0/0` open in production).
3. **Encryption at Rest & Sensitive Field Protection**:
   - Enable Atlas **Encryption at Rest** with Customer-Managed Keys (AWS KMS / GCP Cloud KMS).
   - Keep `hiddenDetail` (private ownership clue) redacted in `serialize_item()` unless the caller is the original reporter or an authenticated `admin`; optionally apply MongoDB **Client-Side Field Level Encryption (CSFLE)** on `hiddenDetail` and `phone`.
   - Always hash user passwords with salted `scrypt` (`app/core/security.py`) before storage and never return `passwordHash` in API responses.
4. **Backups & Disaster Recovery**:
   - Enable **Atlas Cloud Backup** with **Continuous Cloud Backup (Point-in-Time Recovery / PITR)** on M10+ clusters to restore to any second within the retention window.
   - Configure daily snapshots (7-day retention), weekly snapshots (4-week retention), and monthly snapshots (12-month retention) replicated to a secondary region, and test restores quarterly into a staging cluster.
   - Set write concern `w="majority"` and `retryWrites=True` (already configured in `connect_to_mongo()`) so committed reports, claims, and recovery handovers survive primary failover.
