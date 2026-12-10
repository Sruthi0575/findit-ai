# FindIt AI — Python FastAPI & MongoDB Backend

Asynchronous REST API backend for **FindIt AI** built with **FastAPI**, **Motor (async MongoDB)**, **Pydantic v2**, **PyJWT**, and **Gemini Vision (`google-genai`)**.

## Folder Structure

```text
backend/
├── app/
│   ├── __init__.py
│   ├── main.py                # FastAPI app factory, lifespan, CORS, exception handling
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py          # Environment settings via Pydantic Settings
│   │   └── security.py        # scrypt password hashing, PyJWT tokens, RBAC dependencies
│   ├── db/
│   │   ├── __init__.py
│   │   └── mongodb.py         # Async Motor client & unique MongoDB indexes
│   ├── models/
│   │   ├── __init__.py
│   │   └── documents.py       # MongoDB document serializers & hiddenDetail redaction
│   ├── schemas/
│   │   ├── __init__.py
│   │   └── schemas.py         # Pydantic request validation schemas
│   ├── services/
│   │   ├── __init__.py
│   │   ├── storage.py         # Image MIME/magic-byte validation & safe storage
│   │   └── ai_service.py      # Gemini 4 Hydrogen Vision, Matching & Verification agents
│   └── routers/
│       ├── __init__.py
│       ├── auth.py            # Register, Login, Admin Setup, Profile
│       ├── items.py           # Lost/Found CRUD, Image Uploads, My Reports
│       ├── matches.py         # AI Matching Scan & Candidate Retrieval
│       ├── claims.py          # Ownership Verification Questions & Evaluation
│       ├── notifications.py   # User Notifications & Read State
│       └── admin.py           # Admin Stats, Claim Decisions & Recovered Items
├── requirements.txt
├── .env.example
└── README.md
```

## Quick Start

```bash
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env       # Set MONGODB_URI, JWT_SECRET_KEY, GEMINI_API_KEY
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Then point the React frontend to the FastAPI backend by setting `VITE_API_BASE_URL=http://localhost:8000/api` in the root `.env`.

## API Endpoint Reference (`/api`)

| Method | Endpoint | Auth / Role | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/health` | Public | Health check |
| `GET` | `/api/auth/admin-status` | Public | Check admin bootstrap / passcode requirement |
| `POST` | `/api/auth/register` | Public | Register a new student account (returns JWT) |
| `POST` | `/api/auth/admin-setup` | Public / Passcode | Claim initial admin or register admin with `ADMIN_PASSCODE` |
| `POST` | `/api/auth/login` | Public | Authenticate user and receive JWT Bearer token |
| `GET` | `/api/auth/me` | Authenticated | Return current authenticated user |
| `GET` / `PUT` | `/api/profile` | Authenticated | Fetch or update user profile & personal statistics |
| `POST` | `/api/items/lost` | Authenticated | Create lost-item report with optional image upload + AI matching |
| `POST` | `/api/items/found` | Authenticated | Create found-item report with optional image upload + AI matching |
| `GET` | `/api/items` | Authenticated | List, search, filter, and sort all campus lost & found items |
| `GET` | `/api/items/my-reports` | Authenticated | List reports and ownership claims belonging to current user |
| `DELETE` | `/api/items/{item_id}` | Owner / Admin | Delete a report and cascade associated matches/claims |
| `GET` | `/api/uploads/{filename}` | Public | Serve validated uploaded item image safely |
| `GET` | `/api/matches` | Authenticated | Retrieve AI match results sorted by match percentage |
| `POST` | `/api/matches/run` | Authenticated | Trigger multi-agent AI matching scan (duplicate-safe upsert) |
| `POST` | `/api/claims/initiate` | Authenticated | Generate 3 AI ownership verification questions for a match |
| `POST` | `/api/claims/{claim_id}/verify` | Claimant / Admin | Submit ownership answers and run AI evaluation |
| `GET` | `/api/notifications` | Authenticated | Retrieve user notifications and unread counter |
| `PATCH` | `/api/notifications/{id}/read` | Owner | Mark one notification as read |
| `PATCH` | `/api/notifications/read-all` | Owner | Mark all notifications as read |
| `GET` | `/api/admin/stats` | Admin | Retrieve campus-wide lost, found, claim, and recovery stats |
| `GET` | `/api/admin/claims` | Admin | Retrieve all claims with full Q&A, AI confidence & confidential details |
| `PATCH` | `/api/admin/claims/{id}/decision` | Admin | Approve (marks items recovered) or reject a pending claim |
| `PATCH` | `/api/admin/items/{id}/recover` | Admin | Manually mark an item as recovered |
| `GET` | `/api/admin/recovered` | Admin | List all recovered campus items |
