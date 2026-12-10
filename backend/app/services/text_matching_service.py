"""AI-based Semantic Text Matching Engine using Sentence Transformers, cosine similarity, and structured NLP attributes."""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from typing import Any

import numpy as np

from app.core.config import get_settings
from app.models.documents import utc_now_iso

logger = logging.getLogger("findit.text_matching")

OWNERSHIP_SAFETY_NOTICE = (
    "Text similarity only identifies potential candidate matches and NEVER confirms ownership. "
    "Ownership must be verified through verification questions and Campus Administrator approval."
)


class TextModelError(RuntimeError):
    """Raised when the Sentence Transformers runtime cannot be loaded or inference fails."""


_st_lock = threading.Lock()
_st_model: Any | None = None
_st_meta: dict[str, Any] = {}

_STOPWORDS: set[str] = {
    "a", "an", "and", "are", "around", "as", "at", "be", "been", "by", "for", "found", "from",
    "has", "have", "in", "inside", "into", "is", "it", "item", "its", "left", "lost", "made",
    "my", "near", "of", "on", "onto", "or", "our", "outside", "some", "that", "the", "there",
    "this", "to", "very", "was", "were", "with", "small", "big", "large", "new", "old",
}

# Campus Lost & Found synonym & morphological canonicalization table
_SYNONYM_CANONICAL: dict[str, str] = {
    "zipper": "zip",
    "zippered": "zip",
    "zippers": "zip",
    "zips": "zip",
    "billfold": "wallet",
    "cardholder": "wallet",
    "purse": "wallet",
    "wallets": "wallet",
    "rucksack": "backpack",
    "knapsack": "backpack",
    "bookbag": "backpack",
    "backpacks": "backpack",
    "bags": "bag",
    "handbag": "bag",
    "tote": "bag",
    "cellphone": "phone",
    "smartphone": "phone",
    "mobile": "phone",
    "iphone": "phone",
    "phones": "phone",
    "earphones": "headphones",
    "earbuds": "headphones",
    "airpods": "headphones",
    "headset": "headphones",
    "headphone": "headphones",
    "flask": "bottle",
    "tumbler": "bottle",
    "thermos": "bottle",
    "bottles": "bottle",
    "notebook": "book",
    "textbook": "book",
    "binder": "book",
    "books": "book",
    "keys": "key",
    "keychain": "key",
    "keyring": "key",
    "lanyard": "key",
    "eyeglasses": "glasses",
    "spectacles": "glasses",
    "sunglasses": "glasses",
    "grey": "gray",
    "navy": "blue",
    "crimson": "red",
    "maroon": "red",
    "beige": "tan",
    "khaki": "tan",
    "aluminium": "aluminum",
    "stainless": "steel",
    "metallic": "metal",
    "faux": "leather",
    "laptops": "laptop",
    "macbook": "laptop",
    "watches": "watch",
    "smartwatch": "watch",
    "chargers": "charger",
    "adapter": "charger",
    "cables": "cable",
    "cord": "cable",
}

_COLOR_TERMS: set[str] = {
    "black", "white", "silver", "gray", "blue", "red", "green", "yellow",
    "gold", "orange", "purple", "pink", "brown", "tan", "teal", "clear",
}

_FEATURE_MATERIAL_TERMS: set[str] = {
    "leather", "metal", "aluminum", "steel", "plastic", "silicone", "canvas", "nylon",
    "fabric", "cotton", "denim", "glass", "rubber", "wood", "matte", "glossy", "zip",
    "pocket", "strap", "buckle", "button", "magnetic", "sticker", "engraved", "scratch",
    "dent", "cracked", "wireless", "usb", "insulated", "case", "cover", "chain",
}

_KNOWN_BRANDS: set[str] = {
    "apple", "samsung", "sony", "bose", "jbl", "dell", "hp", "lenovo", "asus", "anker",
    "hydroflask", "hydro", "stanley", "yeti", "contigo", "nike", "adidas", "jansport",
    "herschel", "northface", "fossil", "coach", "casio", "seiko", "garmin", "fitbit",
    "rayban", "logitech", "kindle", "ipad", "airpods", "macbook",
}


def _resolve_device(preferred: str = "auto") -> str:
    pref = (preferred or "auto").strip().lower()
    try:
        import torch

        if pref in ("cuda", "cpu", "mps"):
            if pref == "cuda" and not torch.cuda.is_available():
                return "cpu"
            if pref == "mps" and not (hasattr(torch.backends, "mps") and torch.backends.mps.is_available()):
                return "cpu"
            return pref
        if torch.cuda.is_available():
            return "cuda"
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return "mps"
    except ImportError:
        pass
    return "cpu"


def get_sentence_transformer() -> tuple[Any, dict[str, Any]]:
    """Thread-safe lazy loader for the configured Sentence Transformers model."""
    global _st_model, _st_meta
    if _st_model is not None:
        return _st_model, _st_meta

    with _st_lock:
        if _st_model is not None:
            return _st_model, _st_meta

        settings = get_settings()
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise TextModelError(
                "sentence-transformers is not installed. Run: pip install sentence-transformers"
            ) from exc

        device = _resolve_device(settings.text_embedding_device)
        try:
            model = SentenceTransformer(settings.text_embedding_model_name, device=device)
            dim = int(model.get_sentence_embedding_dimension() or 384)
            _st_model = model
            _st_meta = {
                "model": settings.text_embedding_model_name,
                "device": device,
                "dimension": dim,
            }
            logger.info("Loaded SentenceTransformer %s (dim=%d) on %s", _st_meta["model"], dim, device)
            return _st_model, _st_meta
        except Exception as exc:
            raise TextModelError(
                f"Failed to load SentenceTransformer model '{settings.text_embedding_model_name}': {exc}"
            ) from exc


def normalize_token(token: str) -> str:
    low = token.lower().strip()
    if low in _SYNONYM_CANONICAL:
        return _SYNONYM_CANONICAL[low]
    # Simple plural stripping for nouns > 4 chars (e.g., pockets -> pocket)
    if len(low) > 4 and low.endswith("s") and not low.endswith("ss"):
        singular = low[:-1]
        return _SYNONYM_CANONICAL.get(singular, singular)
    return low


def extract_normalized_keywords(text: str) -> list[str]:
    """Extract stopword-filtered, synonym-normalized keywords from an item description."""
    raw_tokens = re.findall(r"[a-zA-Z0-9][a-zA-Z0-9+#-]{1,}", text or "")
    keywords: list[str] = []
    for raw in raw_tokens:
        low = raw.lower()
        if low in _STOPWORDS or len(low) < 2:
            continue
        norm = normalize_token(low)
        if norm not in _STOPWORDS and len(norm) >= 2:
            keywords.append(norm)
    return list(dict.fromkeys(keywords))


def extract_item_attributes(item: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized category, colors, brand, and features from explicit fields + description text."""
    combined_text = " ".join(
        str(x)
        for x in [
            item.get("itemName", ""),
            item.get("description", ""),
            item.get("brand", ""),
            item.get("color", ""),
            " ".join(item.get("features") or []),
        ]
        if x
    )
    tokens = set(extract_normalized_keywords(combined_text))

    colors = {normalize_token(c) for c in re.findall(r"[a-zA-Z]+", str(item.get("color") or "")) if c}
    colors |= {t for t in tokens if t in _COLOR_TERMS}
    colors.discard("unspecified")

    explicit_brand = str(item.get("brand") or "").strip().lower()
    if explicit_brand and explicit_brand != "unspecified":
        brands = {normalize_token(b) for b in re.findall(r"[a-zA-Z0-9]+", explicit_brand) if len(b) >= 2}
    else:
        brands = {t for t in tokens if t in _KNOWN_BRANDS}

    explicit_features = {
        normalize_token(tok)
        for feat in (item.get("features") or [])
        for tok in re.findall(r"[a-zA-Z0-9]{2,}", str(feat))
        if tok.lower() not in _STOPWORDS
    }
    inferred_features = {t for t in tokens if t in _FEATURE_MATERIAL_TERMS}
    features = explicit_features | inferred_features

    category = str(item.get("category") or "").strip()
    return {
        "category": category if category and category.lower() != "unspecified" else "",
        "colors": sorted(colors),
        "brands": sorted(brands),
        "features": sorted(features),
        "keywords": extract_normalized_keywords(combined_text),
    }


def build_canonical_item_text(item: dict[str, Any]) -> tuple[str, str, list[str]]:
    """Construct clean, privacy-safe text for semantic embedding and assess description completeness.

    NOTE: Confidential ownership fields (e.g., hiddenDetail) are intentionally excluded.
    """
    item_name = str(item.get("itemName") or "").strip()
    description = str(item.get("description") or "").strip()
    category = str(item.get("category") or "").strip()
    color = str(item.get("color") or "").strip()
    brand = str(item.get("brand") or "").strip()
    features = [str(f).strip() for f in (item.get("features") or []) if str(f).strip()]
    location = str(item.get("location") or "").strip()

    parts: list[str] = []
    if item_name:
        parts.append(item_name)
    if description:
        parts.append(description)
    if category:
        parts.append(f"Category: {category}")
    if color:
        parts.append(f"Color: {color}")
    if brand:
        parts.append(f"Brand: {brand}")
    if features:
        parts.append(f"Features: {', '.join(features)}")
    if location:
        parts.append(f"Location: {location}")

    canonical = ". ".join(parts).strip()
    warnings: list[str] = []

    if not canonical:
        return "", "missing", ["Both item name and description are missing."]
    if not description:
        warnings.append("Description is missing; matching relies on item name and structured metadata.")
        return canonical, "minimal", warnings
    if len(description) < 15:
        warnings.append("Description is brief; adding color, brand, or distinctive traits improves match accuracy.")
        return canonical, "partial", warnings
    return canonical, "complete", warnings


def _encode_texts_sync(texts: list[str]) -> tuple[list[list[float]], dict[str, Any]]:
    """Generate L2-normalized semantic embeddings using Sentence Transformers."""
    if not texts:
        return [], {"model": "none", "dimension": 0, "device": "cpu"}

    model, meta = get_sentence_transformer()
    try:
        embeddings = model.encode(
            texts,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        vectors = [[round(float(x), 6) for x in row] for row in embeddings]
        return vectors, meta
    except Exception as exc:
        raise TextModelError(f"SentenceTransformer encoding failed: {exc}") from exc


async def generate_text_embedding(item: dict[str, Any]) -> dict[str, Any]:
    """Generate and return a normalized semantic text embedding and extracted NLP attributes."""
    canonical_text, quality, warnings = build_canonical_item_text(item)
    if quality == "missing":
        raise ValueError("Cannot generate text embedding: item description and name are both empty.")

    vectors, meta = await asyncio.to_thread(_encode_texts_sync, [canonical_text])
    attrs = extract_item_attributes(item)

    return {
        "embedding": vectors[0],
        "dimension": meta["dimension"],
        "model": meta["model"],
        "device": meta["device"],
        "canonicalText": canonical_text,
        "descriptionQuality": quality,
        "warnings": warnings,
        "attributes": attrs,
        "generatedAt": utc_now_iso(),
    }


def cosine_similarity_vectors(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two equal-length semantic text embedding vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        raise ValueError("Text embedding vectors must be non-empty and have equal length.")

    a = np.asarray(vec_a, dtype=np.float32)
    b = np.asarray(vec_b, dtype=np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom <= 0.0:
        return 0.0
    sim = float(np.dot(a, b) / denom)
    return max(-1.0, min(1.0, round(sim, 6)))


def compare_structured_attributes(
    lost_attrs: dict[str, Any],
    found_attrs: dict[str, Any],
) -> dict[str, Any]:
    """Compare category, color, brand, features, and normalized keywords between two items."""
    lost_kw = set(lost_attrs.get("keywords") or [])
    found_kw = set(found_attrs.get("keywords") or [])
    matching_keywords = sorted(lost_kw & found_kw)
    keyword_jaccard = (len(matching_keywords) / len(lost_kw | found_kw)) * 100.0 if (lost_kw or found_kw) else 0.0

    component_scores: list[tuple[float, float]] = []  # (score_pct, weight)
    attribute_matches: dict[str, Any] = {
        "categoryMatch": None,
        "matchedColors": [],
        "matchedBrands": [],
        "matchedFeatures": [],
    }

    # Category comparison
    l_cat = str(lost_attrs.get("category") or "").lower()
    f_cat = str(found_attrs.get("category") or "").lower()
    if l_cat and f_cat:
        cat_same = l_cat == f_cat
        attribute_matches["categoryMatch"] = cat_same
        component_scores.append((100.0 if cat_same else 0.0, 0.30))

    # Color comparison
    l_colors = set(lost_attrs.get("colors") or [])
    f_colors = set(found_attrs.get("colors") or [])
    if l_colors and f_colors:
        shared_colors = sorted(l_colors & f_colors)
        attribute_matches["matchedColors"] = shared_colors
        color_pct = (len(shared_colors) / len(l_colors | f_colors)) * 100.0
        component_scores.append((color_pct, 0.25))

    # Brand comparison
    l_brands = set(lost_attrs.get("brands") or [])
    f_brands = set(found_attrs.get("brands") or [])
    if l_brands and f_brands:
        shared_brands = sorted(l_brands & f_brands)
        attribute_matches["matchedBrands"] = shared_brands
        brand_pct = 100.0 if shared_brands else 0.0
        component_scores.append((brand_pct, 0.20))

    # Feature / material comparison
    l_feats = set(lost_attrs.get("features") or [])
    f_feats = set(found_attrs.get("features") or [])
    if l_feats and f_feats:
        shared_feats = sorted(l_feats & f_feats)
        attribute_matches["matchedFeatures"] = shared_feats
        feat_pct = (len(shared_feats) / len(l_feats | f_feats)) * 100.0
        component_scores.append((feat_pct, 0.25))

    if component_scores:
        total_weight = sum(w for _, w in component_scores)
        attribute_score_pct = sum(s * w for s, w in component_scores) / total_weight
    else:
        attribute_score_pct = keyword_jaccard

    return {
        "matchingKeywords": matching_keywords,
        "keywordScorePct": round(keyword_jaccard, 2),
        "attributeScorePct": round(attribute_score_pct, 2),
        "attributeMatches": attribute_matches,
        "hasStructuredOverlap": bool(component_scores),
    }


def score_text_pair_from_embeddings(
    lost_item: dict[str, Any],
    found_item: dict[str, Any],
    *,
    lost_embedding: list[float] | None = None,
    found_embedding: list[float] | None = None,
) -> dict[str, Any]:
    """Calculate combined semantic + keyword + structured attribute text similarity score (0-100%)."""
    lost_attrs = extract_item_attributes(lost_item)
    found_attrs = extract_item_attributes(found_item)
    attr_eval = compare_structured_attributes(lost_attrs, found_attrs)

    semantic_cosine: float | None = None
    semantic_pct: float | None = None
    if lost_embedding and found_embedding and len(lost_embedding) == len(found_embedding):
        semantic_cosine = cosine_similarity_vectors(lost_embedding, found_embedding)
        semantic_pct = round(max(0.0, min(1.0, semantic_cosine)) * 100.0, 2)

    if semantic_pct is not None:
        if attr_eval["hasStructuredOverlap"]:
            combined = 0.60 * semantic_pct + 0.20 * attr_eval["keywordScorePct"] + 0.20 * attr_eval["attributeScorePct"]
        else:
            combined = 0.72 * semantic_pct + 0.28 * attr_eval["keywordScorePct"]
    else:
        # Fallback scoring if semantic embedding was unavailable
        combined = 0.55 * attr_eval["keywordScorePct"] + 0.45 * attr_eval["attributeScorePct"]

    final_score = round(max(0.0, min(100.0, combined)), 2)
    band = "high" if final_score >= 72.0 else ("medium" if final_score >= 52.0 else "low")

    return {
        "semanticCosine": semantic_cosine,
        "semanticScorePct": semantic_pct,
        "keywordScorePct": attr_eval["keywordScorePct"],
        "attributeScorePct": attr_eval["attributeScorePct"],
        "textSimilarityScore": final_score,
        "confidenceBand": band,
        "matchingKeywords": attr_eval["matchingKeywords"],
        "attributeMatches": attr_eval["attributeMatches"],
        "ownershipConfirmed": False,
        "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
    }


async def compare_lost_against_found_descriptions(
    lost_item: dict[str, Any],
    found_items: list[dict[str, Any]],
    *,
    min_score: float = 0.0,
    top_k: int = 10,
) -> dict[str, Any]:
    """Encode a lost description and candidate found descriptions via Sentence Transformers and rank matches."""
    lost_text, lost_quality, lost_warnings = build_canonical_item_text(lost_item)
    if lost_quality == "missing":
        return {
            "status": "skipped",
            "reason": "missing_lost_description",
            "warnings": lost_warnings,
            "rankedMatches": [],
            "skippedCandidates": [],
            "ownershipConfirmed": False,
            "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
        }

    valid_candidates: list[tuple[dict[str, Any], str, str, list[str]]] = []
    skipped: list[dict[str, str]] = []
    for idx, cand in enumerate(found_items):
        cand_id = str(cand.get("id") or f"candidate_{idx + 1}")
        text, quality, warnings = build_canonical_item_text(cand)
        if quality == "missing":
            skipped.append({"candidateId": cand_id, "reason": "missing_description"})
            continue
        valid_candidates.append((cand, text, quality, warnings))

    if not valid_candidates:
        return {
            "status": "completed",
            "descriptionQuality": lost_quality,
            "warnings": lost_warnings,
            "rankedMatches": [],
            "skippedCandidates": skipped,
            "ownershipConfirmed": False,
            "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
        }

    all_texts = [lost_text] + [entry[1] for entry in valid_candidates]
    model_used = "lexical_attribute_fallback"
    dimension = 0
    lost_vec: list[float] | None = None
    cand_vecs: list[list[float] | None] = [None] * len(valid_candidates)

    try:
        vectors, meta = await asyncio.to_thread(_encode_texts_sync, all_texts)
        lost_vec = vectors[0]
        cand_vecs = list(vectors[1:])
        model_used = meta["model"]
        dimension = meta["dimension"]
    except TextModelError as exc:
        logger.warning("SentenceTransformer unavailable; using keyword/attribute fallback (%s)", exc)
        lost_warnings.append(f"Semantic embedding model unavailable ({exc}); scored via synonym & attribute matching.")

    ranked: list[dict[str, Any]] = []
    for (cand, _text, cand_quality, cand_warnings), c_vec in zip(valid_candidates, cand_vecs):
        scored = score_text_pair_from_embeddings(
            lost_item,
            cand,
            lost_embedding=lost_vec,
            found_embedding=c_vec,
        )
        if scored["textSimilarityScore"] < min_score:
            continue
        ranked.append(
            {
                "candidateId": str(cand.get("id") or ""),
                "itemName": cand.get("itemName", ""),
                "reportCode": cand.get("reportCode"),
                "category": cand.get("category"),
                "description": cand.get("description", ""),
                "descriptionQuality": cand_quality,
                "warnings": cand_warnings,
                **scored,
            }
        )

    ranked.sort(key=lambda r: (r["textSimilarityScore"], r["semanticCosine"] or 0.0), reverse=True)
    for rank_idx, entry in enumerate(ranked[:top_k], start=1):
        entry["rank"] = rank_idx

    return {
        "status": "completed",
        "model": model_used,
        "dimension": dimension,
        "descriptionQuality": lost_quality,
        "warnings": lost_warnings,
        "rankedMatches": ranked[:top_k],
        "skippedCandidates": skipped,
        "ownershipConfirmed": False,
        "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
    }
