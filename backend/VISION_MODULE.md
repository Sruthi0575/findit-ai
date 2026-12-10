# FindIt AI — Image Recognition Module (Ultralytics YOLO + OpenCV + Pillow)

Computer vision and visual-feature extraction pipeline powering lost & found photo analysis in **FindIt AI**.

---

## 1. Architecture & Processing Pipeline

Implemented in `app/services/vision_service.py` and exposed via `app/routers/vision.py`:

1. **Upload Validation (`app/services/storage.py`)**: Enforces MIME allowlist (`image/jpeg`, `image/png`, `image/webp`), magic-byte header verification, 5 MB file limit, and UUID path confinement.
2. **Preprocessing (`preprocess_image`)**: Uses Pillow with `Image.MAX_IMAGE_PIXELS = 25_000_000` decompression-bomb protection, EXIF orientation normalization (`exif_transpose`), RGB conversion, and aspect-preserving downscaling to `<= 1280px`.
3. **Object Detection (`get_yolo_model`)**: Lazy-loads an Ultralytics YOLO model (`yolo11n.pt` by default; compatible with `yolov8n.pt` or custom campus-trained weights via `YOLO_MODEL_PATH`), extracting bounding boxes (`xyxy` pixels + normalized `[0..1]`), confidence scores, and mapped campus belonging categories.
4. **OpenCV Visual Attributes (`extract_dominant_colors`, `extract_visual_quality_and_histogram`)**:
   - Runs K-Means clustering (`k=3`) on the detected object crop (or fallback foreground ROI) to extract dominant colors with HSV color naming, hex codes, RGB values, and area percentages.
   - Computes Laplacian sharpness (blur detection), average brightness, and a 24-bin normalized HSV color histogram vector for visual similarity scoring.
5. **Fallback Mechanism for Unsupported & Low-Confidence Objects**:
   - Standard COCO YOLO models do not include every campus belonging (for example, **wallets**, **campus ID cards**, **keys**, **headphones**, or **chargers**).
   - When YOLO returns zero detections, detects an unsupported class, produces confidence below `YOLO_LOW_CONFIDENCE_CUTOFF` (`0.50`), or conflicts with an out-of-vocabulary hint:
     - **Tier A (Multimodal Vision Agent)**: If `GEMINI_API_KEY` is configured, invokes `analyze_item_with_vision_agent()` to identify open-vocabulary objects, brand/model, and distinctive markings.
     - **Tier B (Offline OpenCV Contour ROI Fallback)**: Locates the primary foreground object via Canny edge + morphological contour extraction (`extract_fallback_foreground_bbox`), extracts its dominant color palette and histogram vector, and marks `requiresManualReview: true`.
6. **MongoDB Persistence**: Stores the structured output in `image_analyses` and attaches `imageRecognitionFeatures` directly to the referenced `items` document when `itemId` is supplied.

> **Important Ownership Notice**: Automated object detection and dominant-color analysis narrow candidate matches only—they **cannot** identify or verify the rightful owner on their own. Ownership verification always requires FindIt AI's question-based Verification Agent and Campus Administrator review.

---

## 2. Example Structured JSON Responses

### Example A — Standard YOLO Detection (Water Bottle)
```json
{
  "id": "67a900000000000000000101",
  "userId": "67a100000000000000000001",
  "itemId": "67a200000000000000000010",
  "imageUrl": "/api/uploads/550e8400-e29b-41d4-a716-446655440000.jpg",
  "imageMimeType": "image/jpeg",
  "analysis": {
    "model": "yolo11n.pt",
    "detectedLabel": "Water Bottle",
    "detectedCategory": "Water Bottles & Gear",
    "topConfidence": 0.8942,
    "detections": [
      {
        "label": "Water Bottle",
        "rawYoloClass": "bottle",
        "campusCategory": "Water Bottles & Gear",
        "supportedCampusClass": true,
        "confidence": 0.8942,
        "boundingBox": { "x1": 214, "y1": 86, "x2": 512, "y2": 890 },
        "normalizedBox": { "x1": 0.2229, "y1": 0.0672, "x2": 0.5333, "y2": 0.6953 },
        "dominantColor": "Navy Blue",
        "dominantColorHex": "#1e3a5f"
      }
    ],
    "fallbackRegion": null,
    "visualAttributes": {
      "primaryColor": "Navy Blue",
      "primaryColorHex": "#1e3a5f",
      "colorPalette": [
        { "name": "Navy Blue", "hex": "#1e3a5f", "rgb": [30, 58, 95], "percentage": 68.4 },
        { "name": "Silver / Light Gray", "hex": "#c4c9cf", "rgb": [196, 201, 207], "percentage": 21.2 },
        { "name": "Black", "hex": "#181a1f", "rgb": [24, 26, 31], "percentage": 10.4 }
      ],
      "brightness": 124.6,
      "sharpnessScore": 312.8,
      "isBlurry": false
    },
    "colorHistogramVector": [0.012, 0.045, "... (24 normalized HSV bins)"],
    "dimensions": {
      "originalWidth": 1920,
      "originalHeight": 2560,
      "processedWidth": 960,
      "processedHeight": 1280
    },
    "fallbackUsed": false,
    "fallbackReason": null,
    "fallbackMethod": null,
    "semanticFallback": null,
    "requiresManualReview": false,
    "ownershipNotice": "Object detection and color analysis only assist candidate matching; they cannot independently prove ownership. Ownership must be confirmed via verification questions and Campus Administrator review.",
    "analyzedAt": "2026-12-09T23:35:00+00:00"
  },
  "createdAt": "2026-12-09T23:35:01+00:00"
}
```

### Example B — Unsupported Object Fallback (Campus ID Card / Keys)
```json
{
  "analysis": {
    "model": "yolo11n.pt",
    "detectedLabel": "Campus ID Card",
    "detectedCategory": "ID Cards & Keys",
    "topConfidence": 0.0,
    "detections": [],
    "fallbackRegion": {
      "pixel": { "x1": 180, "y1": 210, "x2": 760, "y2": 620 },
      "normalized": { "x1": 0.1875, "y1": 0.2734, "x2": 0.7917, "y2": 0.8073 }
    },
    "visualAttributes": {
      "primaryColor": "White",
      "primaryColorHex": "#eceff3",
      "colorPalette": [
        { "name": "White", "hex": "#eceff3", "rgb": [236, 239, 243], "percentage": 54.0 },
        { "name": "Navy Blue", "hex": "#1d3b68", "rgb": [29, 59, 104], "percentage": 31.5 },
        { "name": "Black", "hex": "#212529", "rgb": [33, 37, 41], "percentage": 14.5 }
      ],
      "brightness": 168.3,
      "sharpnessScore": 248.4,
      "isBlurry": false
    },
    "fallbackUsed": true,
    "fallbackReason": "no_yolo_detection",
    "fallbackMethod": "multimodal_vision_agent",
    "requiresManualReview": true,
    "ownershipNotice": "Object detection and color analysis only assist candidate matching; they cannot independently prove ownership. Ownership must be confirmed via verification questions and Campus Administrator review."
  }
}
```

---

## 3. Installation & Testing

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # Configure MONGODB_URI, JWT_SECRET_KEY, optional GEMINI_API_KEY & YOLO_MODEL_PATH
uvicorn app.main:app --reload --port 8000
```

Test the endpoint with a valid student or admin JWT (`$TOKEN`):

```bash
curl -s -X POST "http://localhost:8000/api/vision/analyze" \
  -H "Authorization: Bearer $TOKEN" \
  -F "image=@./sample_backpack.jpg" \
  -F "itemName=Navy Laptop Backpack" \
  -F "hintDescription=Found near Science Hall Room 104" \
  -F "location=Science & Engineering Hall"
```
