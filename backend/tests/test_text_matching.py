"""Automated unit tests for the Sentence Transformers AI Text Matching module."""

from __future__ import annotations

import asyncio

import pytest

from app.services import text_matching_service as tms


def test_benchmark_black_leather_wallet_example_similarity_and_keywords() -> None:
    """Verify the canonical FindIt AI lost/found wallet example matches keywords, attributes, and ranks #1."""
    lost_item = {
        "itemName": "Black Wallet",
        "description": "Black leather wallet with a small zip.",
        "category": "Clothing & Accessories",
    }
    matching_found = {
        "id": "found_wallet_1",
        "itemName": "Leather Wallet",
        "description": "Black wallet made of leather with a zipper.",
        "category": "Clothing & Accessories",
    }
    unrelated_found = {
        "id": "found_bottle_2",
        "itemName": "Blue Water Bottle",
        "description": "Blue insulated steel tumbler with campus sticker.",
        "category": "Water Bottles & Gear",
    }

    # Simulated L2-normalized semantic embeddings matching SentenceTransformer behavior
    wallet_vec_a = [0.85, 0.45, 0.25, 0.10]
    wallet_vec_b = [0.83, 0.47, 0.27, 0.11]
    bottle_vec = [0.05, 0.10, 0.15, 0.98]

    wallet_score = tms.score_text_pair_from_embeddings(
        lost_item,
        matching_found,
        lost_embedding=wallet_vec_a,
        found_embedding=wallet_vec_b,
    )
    bottle_score = tms.score_text_pair_from_embeddings(
        lost_item,
        unrelated_found,
        lost_embedding=wallet_vec_a,
        found_embedding=bottle_vec,
    )

    assert {"black", "leather", "wallet", "zip"}.issubset(set(wallet_score["matchingKeywords"]))
    assert "black" in wallet_score["attributeMatches"]["matchedColors"]
    assert {"leather", "zip"}.issubset(set(wallet_score["attributeMatches"]["matchedFeatures"]))
    assert wallet_score["attributeMatches"]["categoryMatch"] is True
    assert wallet_score["textSimilarityScore"] >= 85.0
    assert wallet_score["textSimilarityScore"] > bottle_score["textSimilarityScore"] + 45.0
    assert wallet_score["ownershipConfirmed"] is False


def test_explicit_category_color_brand_and_features_ranking(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify structured category, color, brand, and features influence ranking order."""

    def fake_encode(texts: list[str]) -> tuple[list[list[float]], dict[str, object]]:
        # Give two candidates close semantic similarity so structured attributes cleanly separate them
        vectors = [
            [0.9, 0.4, 0.1],  # lost item
            [0.88, 0.42, 0.12],  # exact brand + color + feature match
            [0.82, 0.48, 0.20],  # wrong brand & color
            [0.10, 0.20, 0.97],  # completely unrelated item
        ]
        return vectors[: len(texts)], {"model": "all-MiniLM-L6-v2", "dimension": 3, "device": "cpu"}

    monkeypatch.setattr(tms, "_encode_texts_sync", fake_encode)

    lost = {
        "itemName": "Sony Headphones",
        "description": "Matte black wireless over-ear headphones in zip case.",
        "category": "Electronics",
        "color": "Black",
        "brand": "Sony",
        "features": ["wireless", "matte", "zip case"],
    }
    candidates = [
        {
            "id": "cand_best",
            "itemName": "Sony Over-Ear Headphones",
            "description": "Black Sony wireless headset found in a matte zippered pouch.",
            "category": "Electronics",
            "color": "Black",
            "brand": "Sony",
            "features": ["wireless", "matte", "zipper"],
        },
        {
            "id": "cand_partial",
            "itemName": "Bose Headphones",
            "description": "Silver wireless headphones without a case.",
            "category": "Electronics",
            "color": "Silver",
            "brand": "Bose",
            "features": ["wireless"],
        },
        {
            "id": "cand_unrelated",
            "itemName": "Calculus Textbook",
            "description": "Hardcover green math textbook with handwritten notes.",
            "category": "Books & Notes",
            "color": "Green",
        },
    ]

    result = asyncio.run(tms.compare_lost_against_found_descriptions(lost, candidates, min_score=0.0, top_k=5))
    ranked = result["rankedMatches"]

    assert result["status"] == "completed"
    assert result["ownershipConfirmed"] is False
    assert [m["candidateId"] for m in ranked] == ["cand_best", "cand_partial", "cand_unrelated"]
    assert ranked[0]["rank"] == 1
    assert ranked[0]["attributeMatches"]["matchedBrands"] == ["sony"]
    assert ranked[0]["attributeMatches"]["matchedColors"] == ["black"]
    assert ranked[0]["textSimilarityScore"] > ranked[1]["textSimilarityScore"] > ranked[2]["textSimilarityScore"]


def test_cosine_similarity_vectors_math() -> None:
    """Verify cosine similarity handles identical, orthogonal, opposite, and invalid vectors."""
    assert tms.cosine_similarity_vectors([1.0, 0.0, 0.0], [1.0, 0.0, 0.0]) == pytest.approx(1.0)
    assert tms.cosine_similarity_vectors([1.0, 0.0, 0.0], [0.0, 1.0, 0.0]) == pytest.approx(0.0)
    assert tms.cosine_similarity_vectors([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)

    with pytest.raises(ValueError):
        tms.cosine_similarity_vectors([1.0, 0.0], [1.0, 0.0, 0.0])
    with pytest.raises(ValueError):
        tms.cosine_similarity_vectors([], [])


def test_missing_and_incomplete_descriptions_handled_gracefully(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify empty descriptions are skipped safely and brief/minimal descriptions produce warnings."""

    def raise_unavailable(_texts: list[str]):
        raise tms.TextModelError("offline weights unavailable")

    monkeypatch.setattr(tms, "_encode_texts_sync", raise_unavailable)

    # 1. Completely missing lost description -> skipped cleanly
    empty_result = asyncio.run(
        tms.compare_lost_against_found_descriptions(
            {"itemName": "", "description": ""},
            [{"id": "f1", "description": "Black leather wallet with zipper"}],
        )
    )
    assert empty_result["status"] == "skipped"
    assert empty_result["reason"] == "missing_lost_description"
    assert empty_result["rankedMatches"] == []
    assert empty_result["ownershipConfirmed"] is False

    # 2. Brief lost description + one missing candidate + one minimal candidate -> completes via fallback
    partial_result = asyncio.run(
        tms.compare_lost_against_found_descriptions(
            {"itemName": "Wallet", "description": "Black zip"},
            [
                {"id": "cand_empty", "itemName": "", "description": ""},
                {"id": "cand_minimal", "itemName": "Black leather wallet", "description": ""},
            ],
        )
    )
    assert partial_result["status"] == "completed"
    assert partial_result["descriptionQuality"] == "partial"
    assert len(partial_result["warnings"]) >= 1
    assert len(partial_result["skippedCandidates"]) == 1
    assert partial_result["skippedCandidates"][0]["candidateId"] == "cand_empty"
    assert len(partial_result["rankedMatches"]) == 1
    assert partial_result["rankedMatches"][0]["descriptionQuality"] == "minimal"
    assert partial_result["rankedMatches"][0]["ownershipConfirmed"] is False


def test_privacy_excludes_hidden_detail_from_canonical_text() -> None:
    """Verify confidential ownership clues (hiddenDetail) are never embedded or exposed."""
    canonical, quality, warnings = tms.build_canonical_item_text(
        {
            "itemName": "Black Leather Wallet",
            "description": "Black leather wallet with a small zip.",
            "category": "Clothing & Accessories",
            "hiddenDetail": "Contains gym membership card #99481 and $20 bill",
        }
    )
    assert quality == "complete"
    assert warnings == []
    assert "99481" not in canonical
    assert "gym membership" not in canonical.lower()
    assert "black leather wallet" in canonical.lower()
