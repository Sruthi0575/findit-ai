# FindIt AI — Sentence Transformers AI Text Matching Guide

This module powers semantic text matching between Lost and Found item descriptions in **FindIt AI – Smart Lost & Found Assistant** using **Python**, **Sentence Transformers** (`all-MiniLM-L6-v2`), **cosine similarity**, synonym-aware keyword extraction, structured attribute scoring (`category`, `color`, `brand`, `features`), **FastAPI**, and **MongoDB Atlas**.

> **Ownership Safety Policy**: Text similarity only identifies *possible candidate matches* (`ownershipConfirmed: false`). It never confirms ownership automatically—claimants must still complete ownership verification questions and receive Campus Administrator approval.

---

## 1. Architecture & Files

| File | Responsibility |
| --- | --- |
| `backend/app/services/text_matching_service.py` | Lazy thread-safe `SentenceTransformer` loader, privacy-safe canonical text builder (excludes `hiddenDetail`), 384-dim L2-normalized embedding generation, cosine similarity, synonym/morphological keyword matcher (`zip` ↔ `zipper`), structured attribute comparator, and offline lexical/attribute fallback. |
| `backend/app/routers/text_matching.py` | Authenticated FastAPI endpoints under `/api/text-match/*` with Pydantic validation, lazy MongoDB embedding caching, deduplicated match persistence, and audit logging. |
| `backend/app/routers/items.py` | Automatically generates and stores `items.textEmbedding` during `POST /api/items/lost` and `POST /api/items/found` report ingestion. |
| `backend/app/db/schemas.py` & `mongodb.py` | 384-dim Atlas Vector Search index definition on `items.textEmbedding` plus indexes on `text_embeddings` and `text_match_runs`. |
| `backend/tests/test_text_matching.py` | Automated `pytest` suite covering the wallet benchmark, structured attribute ranking, cosine vector math, missing/incomplete descriptions, and `hiddenDetail` privacy isolation. |

---

## 2. Installation Commands

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

To install only the text-matching libraries directly:

```bash
pip install "sentence-transformers>=3.2.0" "torch>=2.3.0" "numpy>=1.26.4"
```

### Environment Variables (`backend/.env`)

```env
TEXT_EMBEDDING_MODEL_NAME=all-MiniLM-L6-v2
TEXT_EMBEDDING_DEVICE=auto
TEXT_SIMILARITY_THRESHOLD=0.55
```

- `TEXT_EMBEDDING_MODEL_NAME`: Defaults to `all-MiniLM-L6-v2` (384 dimensions, fast CPU/GPU inference).
- `TEXT_EMBEDDING_DEVICE`: `auto` (prefers CUDA → Apple MPS → CPU), `cpu`, `cuda`, or `mps`.
- `TEXT_SIMILARITY_THRESHOLD`: Default cosine/score threshold (`0.55` = `55%`) for `/match-item/{item_id}` and `/batch-match`.

---

## 3. Scoring Formula & Handling Incomplete Descriptions

Each lost/found pair is scored on a **0–100%** scale:

1. **Semantic Cosine Similarity (60% weight when structured attributes exist, 72% otherwise)**: Cosine similarity between L2-normalized 384-dim `SentenceTransformer` embeddings.
2. **Normalized Keyword Overlap (20% / 28% weight)**: Jaccard overlap after stopword removal and campus Lost & Found synonym normalization (e.g., `zipper` → `zip`, `billfold` → `wallet`, `navy` → `blue`, `earbuds` → `headphones`).
3. **Structured Attributes (20% weight when provided or inferred)**: Compares `category` (30%), `color` (25%), `features/materials` (25%), and `brand` (20%).

### Missing or Incomplete Descriptions
- `missing` (both item name & description empty): Skipped cleanly and returned in `skippedCandidates` / `skippedItems` without failing the request.
- `minimal` (description empty, item name/metadata present): Matched using available name & attributes with an explanatory warning.
- `partial` (description under 15 characters): Matched with a quality warning recommending extra details.
- `complete`: Full semantic + keyword + attribute scoring.

---

## 4. MongoDB & Atlas Vector Search Integration

1. **Item Report Embeddings**: Stored on `items.textEmbedding` (384 floats) and `items.textEmbeddingMeta`.
2. **Embedding History**: Saved in `text_embeddings` (`itemId`, `userId`, `model`, `dimension`, `attributes`, `embedding`).
3. **Deduplicated Match Results**: Persisted into `matches` via `MatchRepository.upsert_match` (`unique` compound index on `(lostItemId, foundItemId)`).
4. **Audit Trail**: Every single-item or batch comparison logs a run document in `text_match_runs`.
5. **MongoDB Atlas Vector Search Index**: Defined in `backend/app/db/schemas.py` (`ATLAS_VECTOR_SEARCH_INDEX`) with `path: "textEmbedding"`, `numDimensions: 384`, `similarity: "cosine"`.

---

## 5. FastAPI API Examples

All endpoints require a valid JWT bearer token or session cookie (`Authorization: Bearer <TOKEN>`).

### A. Compare Lost & Found Descriptions (`POST /api/text-match/compare`)

```bash
curl -X POST http://localhost:8000/api/text-match/compare \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "lostItem": {
      "itemName": "Black Wallet",
      "description": "Black leather wallet with a small zip.",
      "category": "Clothing & Accessories",
      "color": "Black"
    },
    "foundItems": [
      {
        "id": "found-001",
        "itemName": "Leather Wallet",
        "description": "Black wallet made of leather with a zipper.",
        "category": "Clothing & Accessories",
        "color": "Black"
      },
      {
        "id": "found-002",
        "itemName": "Blue Water Bottle",
        "description": "Stainless steel blue flask left near library stairs.",
        "category": "Water Bottles & Gear",
        "color": "Blue"
      }
    ],
    "minScore": 0,
    "topK": 5
  }'
```

**Example Response:**

```json
{
  "status": "completed",
  "model": "all-MiniLM-L6-v2",
  "dimension": 384,
  "descriptionQuality": "complete",
  "warnings": [],
  "rankedMatches": [
    {
      "rank": 1,
      "candidateId": "found-001",
      "itemName": "Leather Wallet",
      "semanticCosine": 0.9124,
      "semanticScorePct": 91.24,
      "keywordScorePct": 100.0,
      "attributeScorePct": 100.0,
      "textSimilarityScore": 94.74,
      "confidenceBand": "high",
      "matchingKeywords": ["black", "leather", "wallet", "zip"],
      "attributeMatches": {
        "categoryMatch": true,
        "matchedColors": ["black"],
        "matchedBrands": [],
        "matchedFeatures": ["leather", "zip"]
      },
      "ownershipConfirmed": false
    }
  ],
  "skippedCandidates": [],
  "ownershipConfirmed": false
}
```

### B. Generate & Store a Text Embedding (`POST /api/text-match/embed`)

```bash
curl -X POST http://localhost:8000/api/text-match/embed \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "itemId": "67a1234567890abcdef12345",
    "itemName": "Black Wallet",
    "description": "Black leather wallet with a small zip.",
    "category": "Clothing & Accessories",
    "color": "Black",
    "features": ["leather", "zip"]
  }'
```

### C. Match One MongoDB Report Against Opposite Reports (`POST /api/text-match/match-item/{item_id}`)

```bash
curl -X POST "http://localhost:8000/api/text-match/match-item/67a1234567890abcdef12345?top_k=10&min_score=55&persist_matches=true" \
  -H "Authorization: Bearer $ACCESS_TOKEN"
```

### D. Batch Match Multiple Lost & Found Reports (`POST /api/text-match/batch-match`)

```bash
curl -X POST http://localhost:8000/api/text-match/batch-match \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "minScore": 55,
    "topK": 20,
    "persistMatches": true
  }'
```

---

## 6. Running Automated Tests

```bash
cd backend
pytest tests/test_text_matching.py -v
```
