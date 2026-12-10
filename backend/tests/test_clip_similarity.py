"""Automated pytest suite for FindIt AI CLIP + PyTorch + Cosine Similarity Matching."""

from __future__ import annotations

import numpy as np
import pytest

from app.services.clip_similarity_service import (
    OWNERSHIP_SAFETY_NOTICE,
    compare_lost_and_found_matrices,
    compute_yolo_compatibility_bonus,
    cosine_similarity_score,
    crop_image_with_bbox,
    rank_candidate_embeddings,
)


def test_cosine_similarity_exact_mathematical_properties():
    v1 = [1.0, 0.0, 0.0, 0.0]
    v2 = [1.0, 0.0, 0.0, 0.0]
    v_orth = [0.0, 1.0, 0.0, 0.0]
    v_opp = [-1.0, 0.0, 0.0, 0.0]

    assert cosine_similarity_score(v1, v2) == pytest.approx(1.0, abs=1e-5)
    assert cosine_similarity_score(v1, v_orth) == pytest.approx(0.0, abs=1e-5)
    assert cosine_similarity_score(v1, v_opp) == pytest.approx(-1.0, abs=1e-5)

    with pytest.raises(ValueError):
        cosine_similarity_score([1.0, 0.0], [1.0, 0.0, 0.0])


def test_rank_candidate_embeddings_orders_descending_and_never_confirms_ownership():
    query = [0.8, 0.6, 0.0, 0.0]
    candidates = [
        {
            "id": "cand-low",
            "label": "Unrelated Umbrella",
            "embedding": [0.0, 0.0, 1.0, 0.0],
            "yoloFeatures": {"detectedCategory": "Water Bottles & Gear", "visualAttributes": {"primaryColor": "Red"}},
        },
        {
            "id": "cand-best",
            "label": "Black Hydro Flask",
            "embedding": [0.79, 0.61, 0.02, 0.0],
            "yoloFeatures": {"detectedCategory": "Water Bottles & Gear", "visualAttributes": {"primaryColor": "Black"}},
        },
        {
            "id": "cand-mid",
            "label": "Dark Tumbler",
            "embedding": [0.6, 0.6, 0.5, 0.0],
            "yoloFeatures": {"detectedCategory": "Water Bottles & Gear", "visualAttributes": {"primaryColor": "Gray"}},
        },
    ]

    query_yolo = {"detectedCategory": "Water Bottles & Gear", "visualAttributes": {"primaryColor": "Black"}}
    ranked = rank_candidate_embeddings(query, candidates, query_yolo=query_yolo, min_cosine=0.5, top_k=5)

    assert len(ranked) == 2
    assert ranked[0]["candidateId"] == "cand-best"
    assert ranked[0]["rank"] == 1
    assert ranked[0]["yoloBonusPct"] == 7.0
    assert ranked[1]["candidateId"] == "cand-mid"
    assert ranked[1]["rank"] == 2
    for match in ranked:
        assert match["ownershipConfirmed"] is False
        assert match["ownershipNotice"] == OWNERSHIP_SAFETY_NOTICE


def test_batch_lost_vs_found_matrix_matching_and_missing_embeddings():
    lost = [
        {"id": "lost-1", "itemName": "Navy Backpack", "embedding": [1.0, 0.0, 0.0]},
        {"id": "lost-missing", "itemName": "No Photo Item", "embedding": None},
    ]
    found = [
        {"id": "found-1", "itemName": "Blue Backpack", "embedding": [0.96, 0.28, 0.0]},
        {"id": "found-2", "itemName": "Silver Laptop", "embedding": [0.0, 0.0, 1.0]},
    ]

    pairs = compare_lost_and_found_matrices(lost, found, min_cosine=0.70, top_k=10)
    assert len(pairs) == 1
    assert pairs[0]["lostItemId"] == "lost-1"
    assert pairs[0]["foundItemId"] == "found-1"
    assert pairs[0]["rank"] == 1
    assert pairs[0]["cosineSimilarity"] > 0.90
    assert pairs[0]["ownershipConfirmed"] is False


def test_yolo_bbox_cropping_and_fallback_behavior():
    img = np.zeros((200, 300, 3), dtype=np.uint8)
    cropped = crop_image_with_bbox(img, {"x1": 100, "y1": 50, "x2": 200, "y2": 150}, pad_ratio=0.1)
    assert cropped.size == (120, 120)

    # Tiny/invalid box falls back to full image safely
    full = crop_image_with_bbox(img, {"x1": 0, "y1": 0, "x2": 2, "y2": 2})
    assert full.size == (300, 200)

    bonus, reasons = compute_yolo_compatibility_bonus(
        {"detectedCategory": "Electronics", "visualAttributes": {"primaryColor": "Black"}},
        {"detectedCategory": "Electronics", "visualAttributes": {"primaryColor": "Black"}},
    )
    assert bonus == 7.0
    assert len(reasons) == 2
