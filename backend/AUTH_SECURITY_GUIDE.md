# FindIt AI — Authentication & Security Guide

Complete authentication architecture, role-based access control matrix, setup instructions, and API testing examples for **FindIt AI** (FastAPI + MongoDB + Argon2id + PyJWT + React).

---

## 1. Security Architecture

- **Password Hashing**: Uses **`argon2-cffi` (Argon2id)** in FastAPI (`time_cost=3, memory_cost=65536, parallelism=4`) and **`scrypt` + constant-time comparison** in the preview Express server. Passwords must be at least 8 characters and include both letters and numbers. Plaintext passwords are never stored or logged.
- **JWT Signing, Expiration & Server-Side Revocation**:
  - Every JWT carries `sub`, `jti` (unique UUID), `role`, `email`, `iat`, and `exp` claims.
  - Tokens are signed with `HS256` using `JWT_SECRET_KEY` from the environment (ephemeral CSPRNG fallback when unset).
  - Calling `POST /api/auth/logout` stores the token's `jti` in `revoked_tokens` (backed by a MongoDB TTL index on `expiresAt` for automatic expiry cleanup), immediately invalidating the token on all protected endpoints.
- **Role-Based Access Control (RBAC)**:
  - Roles (`student` | `admin`) are loaded from MongoDB on every authenticated request (`get_current_user`)—never trusted from frontend request bodies.
  - Public registration (`POST /api/auth/register`) strictly creates `student` accounts.
  - Dedicated login portals (`POST /api/auth/student/login` and `POST /api/auth/admin/login`) enforce role isolation.
  - Admin routes require `Depends(require_admin)`.
- **Rate Limiting & Safe Token Storage**:
  - Auth endpoints are guarded by a sliding-window rate limiter (`15 requests / 60s` per client IP) returning `429 Too Many Requests` with a `Retry-After` header.
  - FastAPI sets an **`HttpOnly`, `SameSite`, `Secure` (in production)** cookie (`findit_access_token`, scoped to `/api`) on login/register and clears it on logout, while also accepting `Authorization: Bearer <token>` headers for API/mobile clients.
  - React enables `withCredentials: true` on Axios (`src/services/api.ts`), keeps Bearer tokens strictly in JS memory (`src/services/tokenStore.ts`)—never in `localStorage` or `sessionStorage`—and silently restores active HttpOnly cookie sessions on page load via `GET /api/auth/me`.
  - Users can rotate passwords via `POST /api/auth/change-password`, which verifies the current password, updates the Argon2id hash, revokes the previous JWT `jti`, and issues a fresh session token.

---

## 2. Role Permission Matrix

| Capability | Student | Administrator | Endpoint |
| :--- | :---: | :---: | :--- |
| Register student account | Yes | — | `POST /api/auth/register` |
| Student login / Admin login | Student | Admin | `POST /api/auth/student/login`, `POST /api/auth/admin/login` |
| Current-user profile, password change & logout | Yes | Yes | `GET /api/auth/me`, `GET/PUT /api/profile`, `POST /api/auth/change-password`, `POST /api/auth/logout` |
| Submit lost & found reports | Yes | Yes | `POST /api/items/lost`, `POST /api/items/found` |
| View own reports & claims | Yes | Yes | `GET /api/items/my-reports` |
| View AI matches & submit ownership claims | Yes | Yes | `GET /api/matches`, `POST /api/claims/initiate`, `POST /api/claims/{id}/verify` |
| View notifications | Yes | Yes | `GET /api/notifications`, `PATCH /api/notifications/*` |
| View all claims with private ownership clues | No (`403`) | Yes | `GET /api/admin/claims` |
| Approve or reject ownership claims | No (`403`) | Yes | `PATCH /api/admin/claims/{id}/decision` |
| Manage recovered items & handover records | No (`403`) | Yes | `PATCH /api/admin/items/{id}/recover`, `GET/PATCH /api/recovery/*` |
| Access campus analytics dashboard | No (`403`) | Yes | `GET /api/admin/stats` |

---

## 3. Setup Instructions

```bash
# 1. Start Python FastAPI + MongoDB backend
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # Configure MONGODB_URI, JWT_SECRET_KEY, GEMINI_API_KEY, ADMIN_PASSCODE
uvicorn app.main:app --reload --port 8000

# 2. Point React frontend to FastAPI (root .env)
VITE_API_BASE_URL=http://localhost:8000/api
```

---

## 4. API Testing Examples (`curl` & `pytest`)

Set `API=http://localhost:8000/api` (or `http://localhost:3000/api` for the built-in preview server):

### A. Register a Student (and Verify Role Escalation Is Ignored)
```bash
curl -s -c cookies.txt -X POST "$API/auth/register" \
  -H "Content-Type: application/json" \
  -d '{
    "fullName": "Alex Rivera",
    "email": "alex.rivera@campus.edu",
    "password": "CampusUser2026",
    "role": "admin",
    "campusId": "STU-501920",
    "department": "Electrical Engineering"
  }'
# Response strictly assigns role: "student" and sets HttpOnly cookie findit_access_token
```

### B. Student Login (Bearer Token + HttpOnly Cookie)
```bash
STUDENT_TOKEN=$(curl -s -c cookies.txt -X POST "$API/auth/student/login" \
  -H "Content-Type: application/json" \
  -d '{"email":"alex.rivera@campus.edu","password":"CampusUser2026"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
```

### C. Verify Protected Profile & Confirm RBAC Blocks Student from Admin Analytics (`403`)
```bash
# Works via HttpOnly cookie OR Bearer header (200 OK)
curl -s -b cookies.txt "$API/auth/me"
curl -s "$API/auth/me" -H "Authorization: Bearer $STUDENT_TOKEN"

# Student attempting admin endpoint MUST return 403 Forbidden
curl -i "$API/admin/stats" -H "Authorization: Bearer $STUDENT_TOKEN"
```

### D. Setup & Login as Campus Administrator
```bash
curl -s -X POST "$API/auth/admin-setup" \
  -H "Content-Type: application/json" \
  -d '{
    "fullName": "Dana Brooks",
    "email": "admin@campus.edu",
    "password": "AdminSecure2026",
    "adminPasscode": "YOUR_ADMIN_PASSCODE"
  }'

ADMIN_TOKEN=$(curl -s -X POST "$API/auth/admin/login" \
  -H "Content-Type: application/json" \
  -d '{"email":"admin@campus.edu","password":"AdminSecure2026"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# Should return 200 OK with campus statistics
curl -s "$API/admin/stats" -H "Authorization: Bearer $ADMIN_TOKEN"
```

### E. Server-Side Logout & Token Revocation Check (`401`)
```bash
# Revoke token server-side and clear HttpOnly cookie
curl -s -b cookies.txt -c cookies.txt -X POST "$API/auth/logout" \
  -H "Authorization: Bearer $STUDENT_TOKEN"

# Reusing the revoked token MUST return 401 Unauthorized
curl -i "$API/auth/me" -H "Authorization: Bearer $STUDENT_TOKEN"
```

### F. Automated Security Test Suite
```bash
cd backend
pytest tests/test_auth_security.py -v
```
