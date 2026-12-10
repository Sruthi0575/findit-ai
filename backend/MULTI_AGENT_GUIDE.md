# FindIt AI — LangGraph Multi-Agent System Architecture & Guide

This module implements a production **7-agent LangGraph `StateGraph`** integrated directly with **FastAPI**, **MongoDB (Motor)**, **Ultralytics YOLO + OpenCV**, **Gemini AI**, and **Firebase Cloud Messaging**.

## 1. Multi-Agent Architecture & Workflow

```
User submits Lost / Found report
        │
        ▼
[1. Orchestrator Agent] ──(failed)──────────────────────────────► END
        │
   (has image?)
   ├── Yes ──► [2. Image Recognition Agent] (YOLO + OpenCV + Gemini Vision)
   │                    │
   └── No ──────────────▼
           [3. Description Understanding Agent] (Gemini NLP + deterministic fallback)
                        │
                        ▼
           [4. Matching Agent] (Image + Text + Location + Date scores; upsert dedupe)
                        │
                 (matches found?)
                 ├── No ────────────────────────────────────────► END (no_matches_found)
                 └── Yes
                        ▼
           [6. Notification Agent] (Match Alert -> MongoDB + FCM)
                        │
                        ▼
           [5. Verification Agent — Prepare] (3 non-leading questions; hiddenDetail protected)
                        │
                        ▼
      ═══ HITL CHECKPOINT 1: LangGraph interrupt("awaiting_claimant_answers") ═══
                        │  (Resumed by Claimant via POST /api/agents/workflows/{id}/submit-answers)
                        ▼
           [5. Verification Agent — Evaluate] (Advisory alignment score ONLY — never auto-approves)
                        │
                        ▼
           [6. Notification Agent] (Admin Review Queue Alert)
                        │
                        ▼
      ═══ HITL CHECKPOINT 2: LangGraph interrupt("awaiting_admin_approval") ═══
                        │  (Resumed by Admin via POST /api/agents/workflows/{id}/admin-decision)
                        ▼
           [6. Notification Agent] (Decision Alert -> Claimant)
                        │
                 (admin approved?)
                 ├── Rejected ──────────────────────────────────► END (completed_rejected)
                 └── Approved
                        ▼
           [7. Recovery Agent] (recovery_records created; items marked recovered)
                        │
                        ▼
                       END (completed_recovered)
```

## 2. Core Policy Guarantees

- **AI Similarity Is Never Proof of Ownership**: Every match record emitted by the Matching Agent carries `"ownershipProof": false` and an explicit disclaimer.
- **Mandatory Human-in-the-Loop Approval**: Verification evaluation is flagged `"advisoryOnly": true` and `"requiresHumanApproval": true`. The Recovery Agent enforces a hard guard blocking execution unless `admin_review.status == "approved"` with a verified `adminId`.
- **Duplicate Match Prevention**: The Matching Agent deduplicates in-memory pairs and persists via `MatchRepository.upsert_match` backed by MongoDB's unique compound index `(lostItemId, foundItemId)`.
- **Confidential Clues Protected**: `hiddenDetail` is never exposed in API responses or verbatim verification questions.

## 3. FastAPI Endpoints

| Method & Endpoint | Auth | Purpose |
| :--- | :--- | :--- |
| `POST /api/agents/workflows/run` | Reporter / Admin | Launch the LangGraph workflow for `reportItemId` |
| `POST /api/agents/workflows/{thread_id}/submit-answers` | Claimant / Admin | Resume HITL Checkpoint 1 with ownership verification answers |
| `POST /api/agents/workflows/{thread_id}/admin-decision` | **Admin Only** | Resume HITL Checkpoint 2 with `approved` or `rejected` decision |
| `GET /api/agents/workflows/{thread_id}` | Owner / Claimant / Admin | Inspect live workflow stage, pending checkpoint, and agent `trace` |
| `GET /api/agents/workflows` | **Admin Only** | List recent workflow runs from MongoDB `agent_workflows` |

### Example `curl` Execution

```bash
# 1. Start workflow for a lost item report
curl -X POST http://localhost:8000/api/agents/workflows/run \
  -H "Authorization: Bearer $STUDENT_JWT" \
  -H "Content-Type: application/json" \
  -d '{"reportItemId": "<LOST_ITEM_OBJECT_ID>"}'

# 2. Resume Checkpoint 1 with claimant's verification answers
curl -X POST http://localhost:8000/api/agents/workflows/$THREAD_ID/submit-answers \
  -H "Authorization: Bearer $STUDENT_JWT" \
  -H "Content-Type: application/json" \
  -d '{"answers": [{"id": "<Q1_ID>", "answer": "Engraved initials AV on the bottom ring."}]}'

# 3. Resume Checkpoint 2 with Human Administrator decision
curl -X POST http://localhost:8000/api/agents/workflows/$THREAD_ID/admin-decision \
  -H "Authorization: Bearer $ADMIN_JWT" \
  -H "Content-Type: application/json" \
  -d '{"decision": "approved", "adminNote": "Verified physical markings.", "handoverLocation": "Engineering Security Desk"}'
```

## 4. Running the Demo & Automated Tests

```bash
cd backend
pip install -r requirements.txt

# Run standalone end-to-end LangGraph demo (no external DB required)
python scripts/run_multi_agent_demo.py

# Run against live MongoDB configured in backend/.env
python scripts/run_multi_agent_demo.py --mongo

# Run full pytest verification suite
pytest tests/test_multi_agent_workflow.py -v
```
