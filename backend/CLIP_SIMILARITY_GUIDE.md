# FindIt AI — CLIP + PyTorch Image Similarity Matching Guide

This module adds deep visual similarity matching using **OpenCLIP (`ViT-B-32`)**, **PyTorch**, and **cosine similarity**, directly integrated with the existing **Ultralytics YOLO** detector, **MongoDB**, and **FastAPI**.

> **Ownership Policy**: Image similarity only identifies **possible visual matches** and ranks candidates for review. It **never** confirms ownership—every response enforces `"ownershipConfirmed": false`, requiring ownership verification questions and human Campus Administrator approval.

---

## 1. Architecture & YOLO Integration Flow

```
Uploaded Item Photo (JPEG/PNG/WebP, <= 5 MB)
        │
        ▼
[Pillow Safe Preprocessor] (EXIF orient, RGB, decompression-bomb guard)
        │
        ▼
[YOLO Image Recognition Module] (`vision_service.py`)
  ├── Detects campus belonging bounding box + category + dominant color
  └── Crops detected object ROI (+10% padding) to remove background clutter
        │
        ▼
[CLIP Visual Encoder — PyTorch (`clip_similarity_service.py`)]
  ├── `open_clip` ViT-B-32 (`openai` weights, auto CUDA/MPS/CPU)
  └── Outputs 512-dim L2-normalized float32 embedding
        │
        ▼
[MongoDB Persistence]
  ├── `items.imageEmbedding` (512-dim vector, ready for Atlas Vector Search)
  ├── `image_embeddings` & `similarity_runs` audit history
  └── `matches` (atomic upsert prevents duplicate lost/found pairs)
        │
        ▼
[PyTorch Cosine Similarity & Ranking]
  ├── Single-query vs N candidates: `torch.matmul(q, C.T)`
  └── Batch M lost vs N found: `torch.matmul(L, F.T)` + optional YOLO category/color bonus
```

---

## 2. Installation Commands

### CPU Environment (Local Dev / Render Standard)
```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### GPU / CUDA Environment (Optional High-Throughput Server)
```bash
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
pip install open-clip-torch>=2.29.0
```

### Environment Variables (`backend/.env`)
```env
CLIP_MODEL_NAME=ViT-B-32
CLIP_PRETRAINED=openai
CLIP_DEVICE=auto
CLIP_SIMILARITY_THRESHOLD=0.62
```

---

## 3. FastAPI Endpoints & `curl` Examples

All endpoints require a valid JWT (`Authorization: Bearer $TOKEN` or `HttpOnly` cookie).

### A. Generate & Store a CLIP Embedding (with YOLO Crop)
```bash
curl -s -X POST "http://localhost:8000/api/similarity/embed" \
  -H "Authorization: Bearer $TOKEN" \
  -F "image=@lost_backpack.jpg" \
  -F "itemId=<OPTIONAL_ITEM_OBJECT_ID>" \
  -F "useYoloCrop=true"
```

### B. Compare Two or More Uploaded Images Directly
```bash
curl -s -X POST "http://localhost:8000/api/similarity/compare" \
  -H "Authorization: Bearer $TOKEN" \
  -F "query_image=@lost_bottle.jpg" \
  -F "candidate_images=@found_bottle_a.jpg" \
  -F "candidate_images=@found_bottle_b.jpg" \
  -F "useYoloCrop=true" \
  -F "minCosineSimilarity=0.50"
```

### C. Match One MongoDB Report Against Opposite-Type Campus Reports
```bash
curl -s -X POST "http://localhost:8000/api/similarity/match-item/<LOST_ITEM_ID>?top_k=5&min_cosine=0.62&persist_matches=true" \
  -H "Authorization: Bearer $TOKEN"
```

### D. Batch-Compare Multiple Lost Images vs. Multiple Found Images
```bash
curl -s -X POST "http://localhost:8000/api/similarity/batch-match" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "minCosineSimilarity": 0.62,
    "topK": 20,
    "persistMatches": true,
    "useYoloCrop": true
  }'
```

---

## 4. Automatic Integration Points

1. **Report Creation (`POST /api/items/lost`, `POST /api/items/found`)**: Automatically runs YOLO recognition followed by YOLO-cropped CLIP embedding extraction and stores `imageEmbedding` on the MongoDB `items` document (non-fatal fallback if weights are unavailable).
2. **YOLO Vision Analysis (`POST /api/vision/analyze`)**: Accepts `computeEmbedding=true` (default) to persist both YOLO features and the 512-dim CLIP embedding in one request.
3. **MongoDB Atlas Vector Search**: `backend/app/db/schemas.py` defines `ATLAS_VECTOR_SEARCH_INDEX` with `path: "imageEmbedding"`, `numDimensions: 512`, `similarity: "cosine"` for scalable approximate nearest-neighbor retrieval.

---

## 5. Testing Instructions

```bash
cd backend
pytest tests/test_clip_similarity.py -v
```
