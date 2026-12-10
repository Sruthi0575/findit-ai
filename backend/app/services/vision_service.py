"""Computer Vision & Deep Learning pipeline for FindIt AI using Ultralytics YOLO, OpenCV, and Pillow."""

from __future__ import annotations

import asyncio
import io
import threading
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import get_settings
from app.models.documents import utc_now_iso
from app.services.ai_service import analyze_item_with_vision_agent

# Prevent Pillow decompression-bomb DoS attacks (~25 megapixels max)
Image.MAX_IMAGE_PIXELS = 25_000_000

# Mapping from COCO YOLO class labels to FindIt AI campus belonging labels & categories
COCO_TO_CAMPUS_MAP: dict[str, tuple[str, str]] = {
    "cell phone": ("Mobile Phone", "Electronics"),
    "laptop": ("Laptop", "Electronics"),
    "keyboard": ("Electronic Accessory (Keyboard)", "Electronics"),
    "mouse": ("Electronic Accessory (Mouse)", "Electronics"),
    "remote": ("Electronic Accessory", "Electronics"),
    "backpack": ("Backpack / Bag", "Bags & Backpacks"),
    "handbag": ("Handbag / Tote", "Bags & Backpacks"),
    "suitcase": ("Luggage / Carry Bag", "Bags & Backpacks"),
    "book": ("Book / Notebook", "Books & Notes"),
    "bottle": ("Water Bottle", "Water Bottles & Gear"),
    "cup": ("Tumbler / Bottle", "Water Bottles & Gear"),
    "umbrella": ("Umbrella", "Water Bottles & Gear"),
    "clock": ("Watch / Timepiece", "Clothing & Accessories"),
    "tie": ("Clothing Accessory", "Clothing & Accessories"),
    "glasses": ("Eyewear", "Clothing & Accessories"),
}

# Campus items outside standard COCO classes that require semantic/open-vocabulary fallback
OUT_OF_COCO_KEYWORDS: dict[str, tuple[str, str]] = {
    "wallet": ("Wallet", "ID Cards & Keys"),
    "id card": ("Campus ID Card", "ID Cards & Keys"),
    "student id": ("Campus ID Card", "ID Cards & Keys"),
    "badge": ("ID Card / Access Badge", "ID Cards & Keys"),
    "key": ("Keys / Keychain", "ID Cards & Keys"),
    "keys": ("Keys / Keychain", "ID Cards & Keys"),
    "headphone": ("Headphones", "Electronics"),
    "headphones": ("Headphones", "Electronics"),
    "earbud": ("Earbuds / Audio Case", "Electronics"),
    "airpod": ("Earbuds / Audio Case", "Electronics"),
    "watch": ("Watch / Smartwatch", "Clothing & Accessories"),
    "charger": ("Electronic Accessory (Charger)", "Electronics"),
    "power bank": ("Electronic Accessory (Power Bank)", "Electronics"),
    "usb": ("Electronic Accessory (USB Drive)", "Electronics"),
    "cable": ("Electronic Accessory (Cable)", "Electronics"),
}

_model_lock = threading.Lock()
_yolo_model: Any | None = None


def get_yolo_model() -> Any:
    """Thread-safe lazy loader for the configured Ultralytics YOLO model."""
    global _yolo_model
    if _yolo_model is None:
        with _model_lock:
            if _yolo_model is None:
                from ultralytics import YOLO

                settings = get_settings()
                _yolo_model = YOLO(settings.yolo_model_path)
    return _yolo_model


def preprocess_image(image_bytes: bytes) -> tuple[np.ndarray, dict[str, int]]:
    """Decode, validate, EXIF-orient, convert to RGB, and resize image safely via Pillow."""
    settings = get_settings()
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            img.verify()
        with Image.open(io.BytesIO(image_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode != "RGB":
                img = img.convert("RGB")

            orig_w, orig_h = img.size
            max_dim = settings.max_image_dimension
            if max(orig_w, orig_h) > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            proc_w, proc_h = img.size
            rgb_array = np.array(img, dtype=np.uint8)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise ValueError(f"Invalid or corrupted image file: {exc}") from exc

    return rgb_array, {
        "originalWidth": orig_w,
        "originalHeight": orig_h,
        "processedWidth": proc_w,
        "processedHeight": proc_h,
    }


def _rgb_to_color_name(r: int, g: int, b: int) -> str:
    """Classify an RGB triplet into a human-readable color name using HSV space."""
    pixel = np.uint8([[[b, g, r]]])  # OpenCV expects BGR
    h, s, v = [int(x) for x in cv2.cvtColor(pixel, cv2.COLOR_BGR2HSV)[0][0]]

    if v < 42:
        return "Black"
    if s < 28:
        if v > 210:
            return "White"
        if v > 155:
            return "Silver / Light Gray"
        return "Gray"
    if h < 10 or h >= 170:
        return "Red"
    if h < 22:
        return "Brown" if v < 140 else "Orange"
    if h < 34:
        return "Beige" if s < 95 else "Yellow"
    if h < 85:
        return "Green"
    if h < 105:
        return "Teal / Cyan"
    if h < 132:
        return "Navy Blue" if v < 120 else "Blue"
    if h < 155:
        return "Purple"
    return "Pink"


def extract_dominant_colors(rgb_roi: np.ndarray, k: int = 3) -> list[dict[str, Any]]:
    """Extract top-k dominant colors from an RGB region using OpenCV K-Means clustering."""
    if rgb_roi.size == 0:
        return []
    resized = cv2.resize(rgb_roi, (96, 96), interpolation=cv2.INTER_AREA)
    pixels = resized.reshape((-1, 3)).astype(np.float32)

    clusters = min(k, len(pixels))
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 15, 1.0)
    _, labels, centers = cv2.kmeans(
        pixels, clusters, None, criteria, 3, cv2.KMEANS_PP_CENTERS
    )
    counts = np.bincount(labels.flatten(), minlength=clusters)
    order = np.argsort(-counts)
    total = float(counts.sum()) or 1.0

    palette: list[dict[str, Any]] = []
    for idx in order:
        r, g, b = [int(round(c)) for c in centers[idx]]
        palette.append(
            {
                "name": _rgb_to_color_name(r, g, b),
                "hex": f"#{r:02x}{g:02x}{b:02x}",
                "rgb": [r, g, b],
                "percentage": round((float(counts[idx]) / total) * 100.0, 1),
            }
        )
    return palette


def extract_visual_quality_and_histogram(rgb_roi: np.ndarray) -> dict[str, Any]:
    """Compute brightness, Laplacian sharpness score, and a 24-bin HSV color histogram vector."""
    bgr = cv2.cvtColor(rgb_roi, cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brightness = float(np.mean(gray))

    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    hist_h = cv2.calcHist([hsv], [0], None, [12], [0, 180]).flatten()
    hist_s = cv2.calcHist([hsv], [1], None, [6], [0, 256]).flatten()
    hist_v = cv2.calcHist([hsv], [2], None, [6], [0, 256]).flatten()
    vec = np.concatenate([hist_h, hist_s, hist_v]).astype(np.float32)
    norm = float(np.linalg.norm(vec)) or 1.0
    normalized_vec = [round(float(x / norm), 5) for x in vec]

    return {
        "brightness": round(brightness, 1),
        "sharpnessScore": round(sharpness, 1),
        "isBlurry": sharpness < 45.0,
        "colorHistogramVector": normalized_vec,
    }


def extract_fallback_foreground_bbox(rgb_img: np.ndarray) -> dict[str, Any]:
    """Locate the primary central object contour when YOLO detects no COCO class."""
    h, w = rgb_img.shape[:2]
    gray = cv2.cvtColor(rgb_img, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 40, 130)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    min_area = (w * h) * 0.03
    valid = [c for c in contours if cv2.contourArea(c) >= min_area]

    if valid:
        largest = max(valid, key=cv2.contourArea)
        x, y, bw, bh = cv2.boundingRect(largest)
        x1, y1, x2, y2 = x, y, min(w, x + bw), min(h, y + bh)
    else:
        # Center 60% crop fallback
        x1, y1 = int(w * 0.2), int(h * 0.2)
        x2, y2 = int(w * 0.8), int(h * 0.8)

    return {
        "pixel": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
        "normalized": {
            "x1": round(x1 / w, 4),
            "y1": round(y1 / h, 4),
            "x2": round(x2 / w, 4),
            "y2": round(y2 / h, 4),
        },
    }


def _detect_hint_out_of_coco(hint_text: str) -> tuple[str, str] | None:
    lowered = hint_text.lower()
    for keyword, mapped in OUT_OF_COCO_KEYWORDS.items():
        if keyword in lowered:
            return mapped
    return None


def _run_yolo_and_opencv_sync(image_bytes: bytes, hint_text: str = "") -> dict[str, Any]:
    settings = get_settings()
    rgb_img, dimensions = preprocess_image(image_bytes)
    h, w = rgb_img.shape[:2]

    model = get_yolo_model()
    results = model.predict(
        source=rgb_img,
        conf=settings.yolo_confidence_threshold,
        iou=settings.yolo_iou_threshold,
        verbose=False,
    )

    detections: list[dict[str, Any]] = []
    if results and len(results) > 0 and results[0].boxes is not None:
        names = results[0].names or {}
        boxes = results[0].boxes
        for i in range(len(boxes)):
            conf = float(boxes.conf[i].item())
            cls_id = int(boxes.cls[i].item())
            raw_label = str(names.get(cls_id, f"class_{cls_id}")).lower()
            x1, y1, x2, y2 = [int(round(v)) for v in boxes.xyxy[i].tolist()]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(w, max(x1 + 1, x2)), min(h, max(y1 + 1, y2))

            mapped = COCO_TO_CAMPUS_MAP.get(raw_label)
            is_supported = mapped is not None
            campus_label, campus_category = mapped if mapped else (raw_label.title(), "Other")

            crop = rgb_img[y1:y2, x1:x2]
            crop_colors = extract_dominant_colors(crop, k=2)

            detections.append(
                {
                    "label": campus_label,
                    "rawYoloClass": raw_label,
                    "campusCategory": campus_category,
                    "supportedCampusClass": is_supported,
                    "confidence": round(conf, 4),
                    "boundingBox": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
                    "normalizedBox": {
                        "x1": round(x1 / w, 4),
                        "y1": round(y1 / h, 4),
                        "x2": round(x2 / w, 4),
                        "y2": round(y2 / h, 4),
                    },
                    "dominantColor": crop_colors[0]["name"] if crop_colors else "Unspecified",
                    "dominantColorHex": crop_colors[0]["hex"] if crop_colors else None,
                }
            )

    detections.sort(
        key=lambda d: (1 if d["supportedCampusClass"] else 0, d["confidence"]),
        reverse=True,
    )

    primary = detections[0] if detections else None
    if primary is not None:
        box = primary["boundingBox"]
        roi = rgb_img[box["y1"] : box["y2"], box["x1"] : box["x2"]]
    else:
        fallback_box = extract_fallback_foreground_bbox(rgb_img)
        px = fallback_box["pixel"]
        roi = rgb_img[px["y1"] : px["y2"], px["x1"] : px["x2"]]

    palette = extract_dominant_colors(roi, k=3)
    quality = extract_visual_quality_and_histogram(roi)

    hint_match = _detect_hint_out_of_coco(hint_text)
    fallback_reason: str | None = None
    if primary is None:
        fallback_reason = "no_yolo_detection"
    elif not primary["supportedCampusClass"]:
        fallback_reason = "unsupported_object_class"
    elif primary["confidence"] < settings.yolo_low_confidence_cutoff:
        fallback_reason = "low_confidence_prediction"
    elif hint_match is not None and primary["campusCategory"] != hint_match[1]:
        fallback_reason = "out_of_vocabulary_campus_item"

    return {
        "model": settings.yolo_model_path,
        "dimensions": dimensions,
        "detections": detections,
        "primaryObject": primary,
        "fallbackRegion": None if primary is not None else extract_fallback_foreground_bbox(rgb_img),
        "visualAttributes": {
            "primaryColor": palette[0]["name"] if palette else "Unspecified",
            "primaryColorHex": palette[0]["hex"] if palette else None,
            "colorPalette": palette,
            "brightness": quality["brightness"],
            "sharpnessScore": quality["sharpnessScore"],
            "isBlurry": quality["isBlurry"],
        },
        "colorHistogramVector": quality["colorHistogramVector"],
        "fallbackNeeded": fallback_reason is not None,
        "fallbackReason": fallback_reason,
        "hintClassification": {"label": hint_match[0], "category": hint_match[1]} if hint_match else None,
        "analyzedAt": utc_now_iso(),
    }


async def analyze_uploaded_photo(
    *,
    image_bytes: bytes,
    image_mime_type: str,
    hint_description: str = "",
    item_name: str = "",
    location: str = "",
) -> dict[str, Any]:
    """Run Ultralytics YOLO + OpenCV extraction, with multimodal semantic fallback for unsupported or low-confidence items."""
    combined_hint = f"{item_name} {hint_description}".strip()
    result = await asyncio.to_thread(_run_yolo_and_opencv_sync, image_bytes, combined_hint)

    fallback_used = False
    fallback_method: str | None = None
    semantic_fallback: dict[str, Any] | None = None

    if result["fallbackNeeded"]:
        fallback_used = True
        settings = get_settings()
        if settings.gemini_api_key and settings.gemini_api_key.strip():
            try:
                semantic_fallback = await analyze_item_with_vision_agent(
                    item_name=item_name or "Unclassified Campus Belonging",
                    description=hint_description or "Analyze the primary personal belonging in this photograph.",
                    category=result["hintClassification"]["category"]
                    if result["hintClassification"]
                    else "Other",
                    location=location or "Campus",
                    image_bytes=image_bytes,
                    image_mime_type=image_mime_type,
                )
                fallback_method = "multimodal_vision_agent"
            except Exception as exc:
                fallback_method = "opencv_contour_color_fallback"
                semantic_fallback = {"warning": f"Multimodal fallback unavailable: {exc}"}
        else:
            fallback_method = "opencv_contour_color_fallback"

    primary = result["primaryObject"]
    if primary and primary["supportedCampusClass"] and not result["fallbackNeeded"]:
        resolved_label = primary["label"]
        resolved_category = primary["campusCategory"]
        confidence = primary["confidence"]
        requires_manual_review = False
    elif result["hintClassification"]:
        resolved_label = result["hintClassification"]["label"]
        resolved_category = result["hintClassification"]["category"]
        confidence = primary["confidence"] if primary else 0.0
        requires_manual_review = True
    elif semantic_fallback and semantic_fallback.get("brandOrModel"):
        resolved_label = semantic_fallback.get("brandOrModel", "Personal Belonging")
        resolved_category = primary["campusCategory"] if primary else "Other"
        confidence = primary["confidence"] if primary else 0.0
        requires_manual_review = True
    else:
        resolved_label = primary["label"] if primary else "Unclassified Belonging"
        resolved_category = primary["campusCategory"] if primary else "Other"
        confidence = primary["confidence"] if primary else 0.0
        requires_manual_review = True

    return {
        "model": result["model"],
        "detectedLabel": resolved_label,
        "detectedCategory": resolved_category,
        "topConfidence": confidence,
        "detections": result["detections"],
        "fallbackRegion": result["fallbackRegion"],
        "visualAttributes": result["visualAttributes"],
        "colorHistogramVector": result["colorHistogramVector"],
        "dimensions": result["dimensions"],
        "fallbackUsed": fallback_used,
        "fallbackReason": result["fallbackReason"],
        "fallbackMethod": fallback_method,
        "semanticFallback": semantic_fallback,
        "requiresManualReview": requires_manual_review,
        "ownershipNotice": (
            "Object detection and color analysis only assist candidate matching; "
            "they cannot independently prove ownership. Ownership must be confirmed "
            "via verification questions and Campus Administrator review."
        ),
        "analyzedAt": result["analyzedAt"],
    }
