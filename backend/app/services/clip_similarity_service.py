"""CLIP + PyTorch + Cosine Similarity Image Matching Engine integrated with YOLO cropping."""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any

import numpy as np
from PIL import Image

from app.core.config import get_settings
from app.models.documents import utc_now_iso
from app.services.vision_service import preprocess_image

logger = logging.getLogger("findit.clip_similarity")

OWNERSHIP_SAFETY_NOTICE = (
    "Image similarity only identifies possible visual matches and NEVER automatically "
    "confirms ownership. Ownership must be verified through verification questions and "
    "human Campus Administrator approval."
)


class CLIPModelError(RuntimeError):
    """Raised when the CLIP/PyTorch runtime cannot be loaded or inference fails."""


_clip_lock = threading.Lock()
_clip_runtime: dict[str, Any] | None = None


def _resolve_torch_device(preferred: str = "auto") -> str:
    import torch

    pref = (preferred or "auto").strip().lower()
    if pref in ("cuda", "cpu", "mps"):
        if pref == "cuda" and not torch.cuda.is_available():
            return "cpu"
        if pref == "mps" and not getattr(torch.backends, "mps", None):
            return "cpu"
        return pref
    if torch.cuda.is_available():
        return "cuda"
    if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def get_clip_runtime() -> dict[str, Any]:
    """Thread-safe lazy loader for PyTorch CLIP (open_clip primary, HuggingFace transformers fallback)."""
    global _clip_runtime
    if _clip_runtime is not None:
        return _clip_runtime

    with _clip_lock:
        if _clip_runtime is not None:
            return _clip_runtime

        settings = get_settings()
        try:
            import torch
        except ImportError as exc:
            raise CLIPModelError(
                "PyTorch is not installed. Run: pip install torch torchvision open-clip-torch"
            ) from exc

        device = _resolve_torch_device(settings.clip_device)

        # Primary backend: open-clip-torch (actively maintained PyTorch CLIP)
        try:
            import open_clip

            model, _, preprocess = open_clip.create_model_and_transforms(
                settings.clip_model_name,
                pretrained=settings.clip_pretrained,
                device=device,
            )
            model.eval()
            _clip_runtime = {
                "backend": "open_clip",
                "model_name": f"{settings.clip_model_name}:{settings.clip_pretrained}",
                "device": device,
                "model": model,
                "preprocess": preprocess,
            }
            logger.info("Loaded OpenCLIP %s on %s", _clip_runtime["model_name"], device)
            return _clip_runtime
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("OpenCLIP load failed (%s); attempting HuggingFace CLIP fallback.", exc)

        # Secondary fallback: HuggingFace transformers CLIPModel
        try:
            from transformers import CLIPModel, CLIPProcessor

            hf_name = "openai/clip-vit-base-patch32"
            processor = CLIPProcessor.from_pretrained(hf_name)
            model = CLIPModel.from_pretrained(hf_name).to(device)
            model.eval()
            _clip_runtime = {
                "backend": "transformers",
                "model_name": hf_name,
                "device": device,
                "model": model,
                "processor": processor,
            }
            logger.info("Loaded HuggingFace CLIP %s on %s", hf_name, device)
            return _clip_runtime
        except Exception as exc:
            raise CLIPModelError(
                f"Unable to initialize CLIP model ({settings.clip_model_name}). "
                f"Ensure open-clip-torch and PyTorch are installed and weights are reachable: {exc}"
            ) from exc


def crop_image_with_bbox(rgb_array: np.ndarray, bbox: dict[str, int] | None, pad_ratio: float = 0.10) -> Image.Image:
    """Crop an RGB numpy image around a YOLO bounding box with padding to remove background clutter."""
    h, w = rgb_array.shape[:2]
    if not bbox:
        return Image.fromarray(rgb_array, mode="RGB")

    try:
        x1 = int(bbox.get("x1", 0))
        y1 = int(bbox.get("y1", 0))
        x2 = int(bbox.get("x2", w))
        y2 = int(bbox.get("y2", h))
    except (TypeError, ValueError):
        return Image.fromarray(rgb_array, mode="RGB")

    bw = max(1, x2 - x1)
    bh = max(1, y2 - y1)
    # Ignore tiny invalid boxes (<2% of image area)
    if (bw * bh) < (w * h * 0.02):
        return Image.fromarray(rgb_array, mode="RGB")

    pad_x = int(bw * pad_ratio)
    pad_y = int(bh * pad_ratio)
    cx1 = max(0, x1 - pad_x)
    cy1 = max(0, y1 - pad_y)
    cx2 = min(w, x2 + pad_x)
    cy2 = min(h, y2 + pad_y)
    return Image.fromarray(rgb_array[cy1:cy2, cx1:cx2], mode="RGB")


def _encode_pil_images_sync(pil_images: list[Image.Image]) -> tuple[list[list[float]], dict[str, Any]]:
    """Convert one or more PIL RGB images into L2-normalized float32 CLIP embedding vectors."""
    if not pil_images:
        return [], {"model": "none", "dimension": 0, "device": "cpu"}

    import torch
    import torch.nn.functional as F

    runtime = get_clip_runtime()
    device = runtime["device"]
    backend = runtime["backend"]

    try:
        with torch.no_grad():
            if backend == "open_clip":
                preprocess = runtime["preprocess"]
                model = runtime["model"]
                batch_tensor = torch.stack([preprocess(img) for img in pil_images]).to(device)
                image_features = model.encode_image(batch_tensor)
            else:
                processor = runtime["processor"]
                model = runtime["model"]
                inputs = processor(images=pil_images, return_tensors="pt").to(device)
                image_features = model.get_image_features(**inputs)

            normalized = F.normalize(image_features.float(), p=2, dim=-1)
            vectors = normalized.detach().cpu().tolist()
    except Exception as exc:
        raise CLIPModelError(f"CLIP embedding inference failed: {exc}") from exc

    dim = len(vectors[0]) if vectors else 0
    return vectors, {
        "model": runtime["model_name"],
        "backend": backend,
        "device": device,
        "dimension": dim,
    }


def _extract_yolo_bbox_from_features(yolo_features: dict[str, Any] | None) -> dict[str, int] | None:
    if not isinstance(yolo_features, dict):
        return None
    primary = yolo_features.get("primaryObject")
    if isinstance(primary, dict) and isinstance(primary.get("boundingBox"), dict):
        return primary["boundingBox"]
    fallback = yolo_features.get("fallbackRegion")
    if isinstance(fallback, dict) and isinstance(fallback.get("pixel"), dict):
        return fallback["pixel"]
    return None


async def extract_clip_embedding_for_image(
    image_bytes: bytes,
    *,
    image_mime_type: str = "image/jpeg",
    yolo_features: dict[str, Any] | None = None,
    use_yolo_crop: bool = True,
) -> dict[str, Any]:
    """Preprocess an uploaded image, optionally apply YOLO bounding-box crop, and generate a CLIP embedding."""
    if not image_bytes:
        raise ValueError("Image payload is empty.")

    rgb_array, dimensions = await asyncio.to_thread(preprocess_image, image_bytes)

    bbox = _extract_yolo_bbox_from_features(yolo_features)
    yolo_used = bbox is not None

    # Integrate with YOLO image recognition module when requested and no prior detections exist
    if use_yolo_crop and bbox is None:
        try:
            from app.services.vision_service import analyze_uploaded_photo

            yolo_features = await analyze_uploaded_photo(
                image_bytes=image_bytes,
                image_mime_type=image_mime_type,
            )
            bbox = _extract_yolo_bbox_from_features(yolo_features)
            yolo_used = bbox is not None
        except Exception as exc:
            logger.info("YOLO pre-crop skipped; encoding full image with CLIP (%s)", exc)

    pil_img = crop_image_with_bbox(rgb_array, bbox if use_yolo_crop else None)
    vectors, meta = await asyncio.to_thread(_encode_pil_images_sync, [pil_img])

    return {
        "embedding": [round(float(v), 6) for v in vectors[0]],
        "dimension": meta["dimension"],
        "model": meta["model"],
        "device": meta["device"],
        "yoloCropApplied": yolo_used and use_yolo_crop,
        "yoloDetectedCategory": (yolo_features or {}).get("detectedCategory"),
        "yoloDetectedLabel": (yolo_features or {}).get("detectedLabel"),
        "yoloPrimaryColor": ((yolo_features or {}).get("visualAttributes") or {}).get("primaryColor"),
        "dimensions": dimensions,
        "generatedAt": utc_now_iso(),
    }


def cosine_similarity_score(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute PyTorch cosine similarity between two equal-length embedding vectors (fallback to NumPy)."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        raise ValueError("Embedding vectors must be non-empty and have matching dimensions.")

    try:
        import torch
        import torch.nn.functional as F

        t_a = torch.tensor(vec_a, dtype=torch.float32).unsqueeze(0)
        t_b = torch.tensor(vec_b, dtype=torch.float32).unsqueeze(0)
        sim = float(F.cosine_similarity(t_a, t_b, dim=-1).item())
    except ImportError:
        a = np.asarray(vec_a, dtype=np.float32)
        b = np.asarray(vec_b, dtype=np.float32)
        denom = float(np.linalg.norm(a) * np.linalg.norm(b))
        sim = float(np.dot(a, b) / denom) if denom > 0 else 0.0

    return max(-1.0, min(1.0, round(sim, 6)))


def cosine_to_percentage(cosine_sim: float) -> float:
    """Map CLIP cosine similarity to a calibrated 0-100% visual match score."""
    # Empirical CLIP ViT-B-32 image-to-image cosine similarities typically span ~0.20 (unrelated) to ~0.95 (same object)
    clamped = max(0.0, min(1.0, cosine_sim))
    return round(clamped * 100.0, 2)


def classify_confidence_band(cosine_sim: float) -> str:
    if cosine_sim >= 0.80:
        return "high"
    if cosine_sim >= 0.65:
        return "medium"
    return "low"


def compute_yolo_compatibility_bonus(
    query_yolo: dict[str, Any] | None,
    candidate_yolo: dict[str, Any] | None,
) -> tuple[float, list[str]]:
    """Compute a small interpretable metadata bonus when YOLO category and primary color agree."""
    if not query_yolo or not candidate_yolo:
        return 0.0, []

    reasons: list[str] = []
    bonus = 0.0

    q_cat = str(query_yolo.get("detectedCategory") or "").strip().lower()
    c_cat = str(candidate_yolo.get("detectedCategory") or "").strip().lower()
    if q_cat and c_cat and q_cat != "other" and q_cat == c_cat:
        bonus += 4.0
        reasons.append(f"YOLO category match ({candidate_yolo.get('detectedCategory')})")

    q_color = str(((query_yolo.get("visualAttributes") or {}).get("primaryColor")) or "").strip().lower()
    c_color = str(((candidate_yolo.get("visualAttributes") or {}).get("primaryColor")) or "").strip().lower()
    if q_color and c_color and q_color != "unspecified" and q_color == c_color:
        bonus += 3.0
        reasons.append(f"Dominant color match ({c_color.title()})")

    return bonus, reasons


def rank_candidate_embeddings(
    query_embedding: list[float],
    candidates: list[dict[str, Any]],
    *,
    query_yolo: dict[str, Any] | None = None,
    min_cosine: float = 0.0,
    top_k: int = 10,
) -> list[dict[str, Any]]:
    """Vectorized PyTorch cosine similarity ranking of candidate items against a query embedding."""
    valid_candidates = [
        c for c in candidates if isinstance(c.get("embedding"), list) and len(c["embedding"]) == len(query_embedding)
    ]
    if not valid_candidates:
        return []

    try:
        import torch
        import torch.nn.functional as F

        q = F.normalize(torch.tensor(query_embedding, dtype=torch.float32).unsqueeze(0), p=2, dim=-1)
        c_mat = F.normalize(
            torch.tensor([c["embedding"] for c in valid_candidates], dtype=torch.float32),
            p=2,
            dim=-1,
        )
        sims = torch.matmul(q, c_mat.T).squeeze(0).detach().cpu().tolist()
    except ImportError:
        q_arr = np.asarray(query_embedding, dtype=np.float32)
        q_norm = float(np.linalg.norm(q_arr)) or 1.0
        q_unit = q_arr / q_norm
        sims = []
        for cand in valid_candidates:
            c_arr = np.asarray(cand["embedding"], dtype=np.float32)
            c_norm = float(np.linalg.norm(c_arr)) or 1.0
            sims.append(float(np.dot(q_unit, c_arr / c_norm)))

    ranked: list[dict[str, Any]] = []
    for cand, raw_sim in zip(valid_candidates, sims):
        cos_val = max(-1.0, min(1.0, round(float(raw_sim), 6)))
        if cos_val < min_cosine:
            continue
        clip_pct = cosine_to_percentage(cos_val)
        yolo_bonus, yolo_reasons = compute_yolo_compatibility_bonus(query_yolo, cand.get("yoloFeatures"))
        combined_score = min(100.0, round(clip_pct + yolo_bonus, 2))
        ranked.append(
            {
                "candidateId": cand["id"],
                "label": cand.get("label", cand["id"]),
                "reportCode": cand.get("reportCode"),
                "category": cand.get("category"),
                "imageUrl": cand.get("imageUrl"),
                "cosineSimilarity": cos_val,
                "similarityScorePct": clip_pct,
                "yoloBonusPct": yolo_bonus,
                "combinedVisualScore": combined_score,
                "confidenceBand": classify_confidence_band(cos_val),
                "matchedSignals": yolo_reasons,
                "ownershipConfirmed": False,
                "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
            }
        )

    ranked.sort(key=lambda r: (r["combinedVisualScore"], r["cosineSimilarity"]), reverse=True)
    for idx, entry in enumerate(ranked[:top_k], start=1):
        entry["rank"] = idx
    return ranked[:top_k]


def compare_lost_and_found_matrices(
    lost_entries: list[dict[str, Any]],
    found_entries: list[dict[str, Any]],
    *,
    min_cosine: float = 0.62,
    top_k: int = 25,
) -> list[dict[str, Any]]:
    """Batch-compare M lost image embeddings against N found image embeddings via PyTorch matrix multiplication."""
    valid_lost = [e for e in lost_entries if isinstance(e.get("embedding"), list) and len(e["embedding"]) > 0]
    valid_found = [e for e in found_entries if isinstance(e.get("embedding"), list) and len(e["embedding"]) > 0]
    if not valid_lost or not valid_found:
        return []

    dim = len(valid_lost[0]["embedding"])
    valid_lost = [e for e in valid_lost if len(e["embedding"]) == dim]
    valid_found = [e for e in valid_found if len(e["embedding"]) == dim]
    if not valid_lost or not valid_found:
        return []

    try:
        import torch
        import torch.nn.functional as F

        l_mat = F.normalize(torch.tensor([e["embedding"] for e in valid_lost], dtype=torch.float32), p=2, dim=-1)
        f_mat = F.normalize(torch.tensor([e["embedding"] for e in valid_found], dtype=torch.float32), p=2, dim=-1)
        sim_matrix = torch.matmul(l_mat, f_mat.T).detach().cpu().tolist()
    except ImportError:
        l_arr = np.asarray([e["embedding"] for e in valid_lost], dtype=np.float32)
        f_arr = np.asarray([e["embedding"] for e in valid_found], dtype=np.float32)
        l_arr /= np.maximum(np.linalg.norm(l_arr, axis=1, keepdims=True), 1e-8)
        f_arr /= np.maximum(np.linalg.norm(f_arr, axis=1, keepdims=True), 1e-8)
        sim_matrix = np.matmul(l_arr, f_arr.T).tolist()

    pairs: list[dict[str, Any]] = []
    for i, lost in enumerate(valid_lost):
        for j, found in enumerate(valid_found):
            cos_val = max(-1.0, min(1.0, round(float(sim_matrix[i][j]), 6)))
            if cos_val < min_cosine:
                continue
            clip_pct = cosine_to_percentage(cos_val)
            yolo_bonus, yolo_reasons = compute_yolo_compatibility_bonus(
                lost.get("yoloFeatures"), found.get("yoloFeatures")
            )
            combined = min(100.0, round(clip_pct + yolo_bonus, 2))
            pairs.append(
                {
                    "lostItemId": lost["id"],
                    "lostReportCode": lost.get("reportCode"),
                    "lostItemName": lost.get("itemName"),
                    "foundItemId": found["id"],
                    "foundReportCode": found.get("reportCode"),
                    "foundItemName": found.get("itemName"),
                    "cosineSimilarity": cos_val,
                    "similarityScorePct": clip_pct,
                    "yoloBonusPct": yolo_bonus,
                    "combinedVisualScore": combined,
                    "confidenceBand": classify_confidence_band(cos_val),
                    "matchedSignals": yolo_reasons,
                    "ownershipConfirmed": False,
                    "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
                }
            )

    pairs.sort(key=lambda p: (p["combinedVisualScore"], p["cosineSimilarity"]), reverse=True)
    for rank_idx, item in enumerate(pairs[:top_k], start=1):
        item["rank"] = rank_idx
    return pairs[:top_k]
