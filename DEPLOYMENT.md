# FindIt AI — Production Deployment & Operations Runbook

This guide covers end-to-end local Docker development and cloud production deployment for **FindIt AI**:

- **Frontend**: React + Vite SPA on **Vercel** (HTTPS, global CDN, SPA rewrites, security headers)
- **Backend**: Python FastAPI + Gunicorn/Uvicorn Docker container on **Render** (structured JSON logs, liveness & readiness probes)
- **Database**: **MongoDB Atlas** (TLS, SCRAM-SHA-256 least-privilege user, automated backups)
- **Image Storage**: **Cloudflare R2** or **AWS S3** (S3-compatible object storage, with local persistent disk fallback)
- **Push Notifications**: **Firebase Cloud Messaging (FCM)** via server-only Firebase Admin SDK credentials

> **Security Rule**: Never place `MONGODB_URI`, `JWT_SECRET_KEY`, `GEMINI_API_KEY`, `S3_SECRET_ACCESS_KEY`, `ADMIN_PASSCODE`, or `FIREBASE_SERVICE_ACCOUNT_JSON` inside frontend code or `VITE_*` variables. Only `VITE_API_BASE_URL` is exposed to the browser bundle.

---

## 1. Architecture Overview

```
Browser (HTTPS)
   │
   ├──► Vercel CDN (React + Vite SPA)           [vercel.json]
   │         │  Axios HTTPS + Bearer JWT
   │         ▼
   └──► Render Web Service (FastAPI Docker)     [render.yaml + backend/Dockerfile]
             │
             ├──► MongoDB Atlas (Motor Async)   [TLS + SCRAM auth]
             ├──► S3 / Cloudflare R2 Bucket     [Persistent uploaded photos]
             ├──► Gemini AI + Ultralytics YOLO  [Image intelligence & matching]
             └──► Firebase Cloud Messaging      [Server-side multicast push]
```

---

## 2. Local Full-Stack Development (Docker Compose)

Run MongoDB, FastAPI (with Gunicorn/Uvicorn), and the Nginx-served React frontend together locally:

1. Create `backend/.env` from the template:
   ```bash
   cp backend/.env.example backend/.env
   ```
2. Generate a strong local `JWT_SECRET_KEY` and set `ADMIN_PASSCODE` (and optional `GEMINI_API_KEY`) inside `backend/.env`:
   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
3. Build and start all three containers:
   ```bash
   docker compose up --build -d
   ```
4. Verify container health:
   ```bash
   curl -s http://localhost:8000/api/health
   curl -s http://localhost:8000/api/health/ready
   ```
5. Open the app at `http://localhost:8080` (Nginx serves the React SPA and proxies `/api/*` to `backend:8000`).
6. Tail structured JSON backend logs:
   ```bash
   docker compose logs -f backend
   ```
7. Stop and clean up:
   ```bash
   docker compose down        # keeps mongo_data & backend_uploads volumes
   docker compose down -v     # wipes local volumes for a fresh reset
   ```

---

## 3. Production Build Instructions

### Frontend Production Bundle
```bash
npm ci
VITE_API_BASE_URL=https://api.yourcampusdomain.edu/api npm run build
# Outputs optimized static bundle to ./dist
```

### Backend Production Image
```bash
docker build -t findit-ai-backend:latest -f backend/Dockerfile backend
```

### Smoke-Test Built Backend Container Locally
```bash
docker run --rm -p 8000:8000 --env-file backend/.env findit-ai-backend:latest
```

---

## 4. MongoDB Atlas Setup

1. Create a cluster in **MongoDB Atlas** (M10+ recommended for production campus workloads; M0 works for staging).
2. Under **Database Access**, create a dedicated SCRAM user (e.g., `findit_app`) with least-privilege role **`readWrite`** scoped **only** to the `findit_ai` database (do not grant `atlasAdmin`).
3. Under **Network Access**:
   - Add your **Render outbound static IP addresses** (recommended on paid Render plans) or configure AWS/GCP PrivateLink.
   - Avoid `0.0.0.0/0` in production unless unavoidable during initial staging verification.
4. Copy the `mongodb+srv://` driver connection string with TLS enabled:
   ```
   mongodb+srv://findit_app:<URL_ENCODED_PASSWORD>@cluster0.xxxxx.mongodb.net/findit_ai?retryWrites=true&w=majority&tls=true
   ```
5. Enable **Continuous Cloud Backup (Point-in-Time Recovery)** on production clusters.
6. On first startup, `backend/app/db/mongodb.py` automatically applies `$jsonSchema` validators and creates all required unique, compound, and text indexes across `users`, `items`, `matches`, `claims`, `notifications`, `recovery_records`, `revoked_tokens`, and `image_analyses`.

---

## 5. Persistent Cloud Image Storage (AWS S3 or Cloudflare R2)

Render container filesystems are ephemeral unless backed by an S3-compatible bucket (recommended for horizontal scaling) or a Render Persistent Disk.

### Option A — Cloudflare R2 or AWS S3 (Recommended)
1. Create a bucket (e.g., `findit-ai-uploads`) with public read access only for the `/items/*` prefix (or serve via a dedicated CDN domain).
2. Create a scoped IAM user / R2 API token with **only** `s3:PutObject` and `s3:GetObject` on `arn:aws:s3:::findit-ai-uploads/items/*`.
3. Set these backend environment variables:
   ```env
   STORAGE_BACKEND=s3
   S3_BUCKET_NAME=findit-ai-uploads
   S3_REGION=auto
   S3_ENDPOINT_URL=https://<ACCOUNT_ID>.r2.cloudflarestorage.com   # omit for standard AWS S3
   S3_ACCESS_KEY_ID=<ACCESS_KEY>
   S3_SECRET_ACCESS_KEY=<SECRET_KEY>
   S3_PUBLIC_BASE_URL=https://media.yourcampusdomain.edu
   ```

### Option B — Render Persistent Disk
Set `STORAGE_BACKEND=local` and `UPLOAD_DIR=/app/uploads`. The included `render.yaml` mounts a 5 GB persistent disk at `/app/uploads`. Note that persistent disks limit the Render service to a single instance.

---

## 6. Firebase Cloud Messaging (FCM) Secure Setup

FindIt AI dispatches real-time push notifications from the **backend only** using `firebase-admin`.

1. In the Firebase Console, open **Project Settings -> Service Accounts** and click **Generate new private key** to download the JSON file.
2. **Never commit this JSON file to Git or place it in the frontend.**
3. Minify the JSON onto a single line for cloud environment variable injection:
   ```bash
   python3 -c "import json, sys; print(json.dumps(json.load(open(sys.argv[1]))))" service-account.json
   ```
4. Paste the minified single-line JSON string into Render's secret environment variable `FIREBASE_SERVICE_ACCOUNT_JSON`.
5. Clients register device tokens via authenticated `POST /api/notifications/device-token` and remove them on logout via `DELETE /api/notifications/device-token`.
6. Confirm readiness shows `"fcmConfigured": true` at `GET /api/health/ready`.

---

## 7. Backend Deployment on Render

1. Push the repository to GitHub/GitLab.
2. In the **Render Dashboard**, choose **New -> Blueprint** and select this repository. Render reads `/render.yaml` automatically.
3. Configure the required secret environment variables (`sync: false` in `render.yaml`):
   - `MONGODB_URI`
   - `GEMINI_API_KEY`
   - `ADMIN_PASSCODE`
   - `CORS_ORIGINS` (exact Vercel origin, e.g., `https://findit-ai.vercel.app` — no trailing slash, no `*`)
   - `S3_*` variables (if `STORAGE_BACKEND=s3`)
   - `FIREBASE_SERVICE_ACCOUNT_JSON` (optional, enables FCM push notifications)
4. **Instance Sizing**: Select at least **Standard (2 GB RAM)** if running Ultralytics YOLO inference in-process (`yolo11n.pt` + PyTorch + OpenCV + 2 Gunicorn workers require ~1.2–1.6 GB RAM). Set `WEB_CONCURRENCY=1` if running on 1 GB RAM.
5. **HTTPS**: Render provisions and renews TLS certificates automatically on `*.onrender.com` and custom domains. FastAPI adds `Strict-Transport-Security` when `ENVIRONMENT=production`.
6. **Health Checks**: Render monitors `GET /api/health/ready` (verifies live MongoDB ping) before routing traffic during zero-downtime deployments.

---

## 8. Frontend Deployment on Vercel

1. In the **Vercel Dashboard**, import the repository (Framework Preset: **Vite**; `/vercel.json` is detected automatically).
2. Add the single public environment variable in **Project Settings -> Environment Variables**:
   - `VITE_API_BASE_URL` = `https://<your-render-service>.onrender.com/api`
3. Deploy. Vercel builds `dist/`, enables automatic HTTPS/TLS, applies SPA route rewrites (`/(.*) -> /index.html`), and sets `HSTS`, `X-Content-Type-Options`, and `Referrer-Policy` headers.
4. Copy the final Vercel production URL (e.g., `https://findit-ai.vercel.app`) and add it to the Render backend's `CORS_ORIGINS` environment variable, then redeploy/restart the backend so CORS preflight requests succeed.

---

## 9. Deployment, Rollback & Restart Procedures

### Standard Zero-Downtime Deployment
1. Merge tested changes into `main`.
2. Render builds the new Docker image, starts the container, and polls `GET /api/health/ready` until it returns HTTP `200` (`"database": "connected"`).
3. Only after readiness passes does Render switch live traffic and send `SIGTERM` to old Gunicorn workers (`--graceful-timeout 30`).
4. Vercel atomically promotes the new immutable SPA build.

### Controlled Restart Procedure
- **Render**: Open the service -> **Manual Deploy -> Restart service** (or redeploy a previous commit from **Events** for instant rollback).
- **Docker Compose**:
  ```bash
  docker compose restart backend
  docker compose up -d --no-deps --build backend
  ```
- **Post-restart verification**:
  ```bash
  curl -fsS https://<your-backend-domain>/api/health/ready
  ```

### Logging & Observability
- FastAPI emits newline-delimited **JSON logs** to `stdout` (`app/core/logging_config.py`) containing `timestamp`, `level`, `logger`, `request_id`, `method`, `path`, `status_code`, `duration_ms`, and `client_ip`.
- Authorization headers, passwords, and raw request bodies are **never logged**.
- Forward Render log streams to Datadog, Better Stack, or Grafana Loki for alerting on `status_code >= 500` or `/api/health/ready` failures.

---

## 10. Troubleshooting Guide

| Symptom | Likely Cause | Resolution |
| :--- | :--- | :--- |
| **CORS error in browser console** (`No 'Access-Control-Allow-Origin' header`) | `CORS_ORIGINS` on Render does not exactly match the Vercel origin (e.g., trailing `/` or `http://` vs `https://`), or preview deploy URL isn't listed. | Set `CORS_ORIGINS=https://your-app.vercel.app` (comma-separated for multiple domains, no trailing slash) and restart the backend. |
| **`/api/health/ready` returns `503 not_ready`** | Render IP not allowlisted in MongoDB Atlas, wrong password encoding in `MONGODB_URI`, or cluster paused. | Verify Atlas Network Access includes Render's outbound IPs, URL-encode special characters in the DB password, and check backend JSON logs for the Motor connection error. |
| **Users logged out with `401 Unauthorized` after redeploy** | `JWT_SECRET_KEY` was left empty, causing an ephemeral secret to regenerate on restart. | Ensure a persistent 32+ character `JWT_SECRET_KEY` is configured in Render environment variables. |
| **Image upload fails with `413 Payload Too Large` or `504 Gateway Timeout`** | File exceeds 5 MB app limit, Nginx `client_max_body_size` is too low, or first YOLO weight download timed out. | Confirm image is <= 5 MB (JPEG/PNG/WebP), keep `client_max_body_size 10m` in `nginx.conf`, and keep Gunicorn `--timeout 120`. |
| **Backend container OOM-killed (`Exit Code 137`) on Render** | Multiple Gunicorn workers each loading PyTorch/YOLO exceeded plan memory. | Upgrade to Render Standard (2 GB+ RAM) or reduce `WEB_CONCURRENCY=1`. |
| **S3/R2 upload returns `403 AccessDenied` or broken image URL** | Bucket IAM policy missing `s3:PutObject`, or `S3_PUBLIC_BASE_URL` points to private endpoint. | Verify token permissions on `items/*` and confirm `S3_PUBLIC_BASE_URL` serves public GET objects over HTTPS. |
| **FCM push alerts skipped (`"fcmConfigured": false`)** | Malformed JSON in `FIREBASE_SERVICE_ACCOUNT_JSON` (escaped `\n` broken in private key). | Re-generate the single-line JSON using Python `json.dumps(json.load(...))` and verify startup logs show `Firebase Cloud Messaging initialized successfully.` |
| **Refreshing `/admin` or `/matches` on Vercel returns `404`** | SPA rewrite missing or overridden. | Confirm `/vercel.json` is at the repository root with `"source": "/(.*)", "destination": "/index.html"`. |
