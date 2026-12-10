"""4. Matching Agent: compares lost and found items across image, text, location, and date signals."""

from __future__ import annotations

import logging
import re
from datetime import date as dt_date
from typing import Any

from bson import ObjectId

from app.agents.state import FindItWorkflowState, MatchCandidateResult
from app.core.config import get_settings
from app.db.mongodb import get_database
from app.db.repositories import MatchRepository
from app.models.documents import utc_now_iso
from app.services.ai_service import run_multi_agent_matching

logger = logging.getLogger("findit.agents.matching")

MATCH_SCORE_THRESHOLD = 40
OWNERSHIP_DISCLAIMER = "AI similarity score is an investigative lead only and is NOT proof of ownership."


def _tokenize(text: str) -> set[str]:
    return {t.lower() for t in re.findall(r"[a-zA-Z0-9]{2,}", text or "")}


def _jaccard_pct(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return round((len(a & b) / len(a | b)) * 100.0, 2)


def _compute_date_score(date_a: str | None, date_b: str | None) -> float:
    if not date_a or not date_b:
        return 50.0
    try:
        da = dt_date.fromisoformat(str(date_a)[:10])
        db = dt_date.fromisoformat(str(date_b)[:10])
        days = abs((da - db).days)
        if days == 0:
            return 100.0
        if days == 1:
            return 88.0
        if days <= 3:
            return 72.0
        if days <= 7:
            return 52.0
        if days <= 14:
            return 30.0
        return 12.0
    except ValueError:
        return 50.0


def _compute_image_similarity(
    source_report: dict[str, Any],
    source_image: dict[str, Any],
    candidate: dict[str, Any],
) -> tuple[float, list[str]]:
    attrs: list[str] = []
    score = 0.0

    src_cat = (source_image.get("primaryCategory") or source_report.get("category") or "").lower()
    cand_cv = candidate.get("imageRecognitionFeatures") or {}
    cand_vi = candidate.get("visualIntelligence") or {}
    cand_cat = (cand_cv.get("primaryCategory") or candidate.get("category") or "").lower()

    if src_cat and cand_cat and (src_cat == cand_cat or src_cat in cand_cat or cand_cat in src_cat):
        score += 45.0
        attrs.append(f"category:{candidate.get('category')}")

    src_colors = {c.lower() for c in (source_image.get("dominantColors") or []) if c and c.lower() != "unspecified"}
    cand_colors = {
        c.get("name", "").lower()
        for c in (cand_cv.get("dominantColors") or [])
        if isinstance(c, dict) and c.get("name")
    }
    if cand_vi.get("primaryColor"):
        cand_colors.add(str(cand_vi["primaryColor"]).lower())

    shared_colors = src_colors & cand_colors
    if shared_colors:
        score += 35.0
        attrs.append(f"color:{sorted(shared_colors)[0]}")

    src_feats = _tokenize(" ".join(source_image.get("visualFeatures") or []) + " " + source_image.get("visualSummary", ""))
    cand_feats = _tokenize(
        " ".join(cand_vi.get("distinctiveMarks") or [])
        + " "
        + str(cand_vi.get("material", ""))
        + " "
        + str(cand_vi.get("brandOrModel", ""))
        + " "
        + str(cand_vi.get("visualSummary", ""))
    )
    feat_overlap = _jaccard_pct(src_feats, cand_feats)
    score += min(20.0, feat_overlap * 0.4)
    if feat_overlap >= 25.0:
        attrs.append("visual-traits")

    return min(100.0, round(score, 2)), attrs


def _score_candidate_deterministic(
    source_report: dict[str, Any],
    source_image: dict[str, Any],
    source_desc: dict[str, Any],
    candidate: dict[str, Any],
) -> dict[str, Any]:
    image_score, image_attrs = _compute_image_similarity(source_report, source_image, candidate)

    src_text_tokens = set(source_desc.get("keywords") or []) | _tokenize(
        f"{source_report.get('itemName', '')} {source_report.get('description', '')}"
    )
    cand_desc = candidate.get("descriptionProfile") or {}
    cand_text_tokens = set(cand_desc.get("keywords") or []) | _tokenize(
        f"{candidate.get('itemName', '')} {candidate.get('description', '')}"
    )
    text_overlap = _jaccard_pct(src_text_tokens, cand_text_tokens)
    same_category_bonus = 25.0 if source_report.get("category") == candidate.get("category") else 0.0
    text_score = min(100.0, round(text_overlap * 1.4 + same_category_bonus, 2))

    src_loc = set(source_desc.get("locationTokens") or []) | _tokenize(source_report.get("location", ""))
    cand_loc = set(cand_desc.get("locationTokens") or []) | _tokenize(candidate.get("location", ""))
    location_score = _jaccard_pct(src_loc, cand_loc)
    if source_report.get("location", "").strip().lower() == candidate.get("location", "").strip().lower() and src_loc:
        location_score = 100.0

    date_score = _compute_date_score(source_report.get("date"), candidate.get("date"))

    has_visual = source_image.get("status") in ("completed", "fallback")
    if has_visual:
        overall = round(0.35 * image_score + 0.30 * text_score + 0.20 * location_score + 0.15 * date_score)
    else:
        overall = round(0.15 * image_score + 0.45 * text_score + 0.25 * location_score + 0.15 * date_score)

    matched_attrs = list(image_attrs)
    shared_keywords = sorted(src_text_tokens & cand_text_tokens)[:3]
    if shared_keywords:
        matched_attrs.append(f"keywords:{','.join(shared_keywords)}")
    if location_score >= 50.0:
        matched_attrs.append(f"location:{candidate.get('location')}")
    if date_score >= 70.0:
        matched_attrs.append("date-proximity")

    return {
        "imageSimilarityScore": image_score,
        "textSimilarityScore": text_score,
        "locationScore": round(location_score, 2),
        "dateSimilarityScore": date_score,
        "overallMatchScore": max(0, min(100, int(overall))),
        "matchedAttributes": list(dict.fromkeys(matched_attrs))[:4],
        "agentReasoning": (
            f"Multi-signal comparison: image={image_score}%, text={text_score}%, "
            f"location={location_score}%, date={date_score}%. {OWNERSHIP_DISCLAIMER}"
        ),
    }


async def matching_agent_node(state: FindItWorkflowState) -> dict[str, Any]:
    """Compare the report against opposite-type MongoDB reports and upsert deduplicated matches."""
    report = state.get("report") or {}
    report_item_id = state.get("report_item_id", "")
    report_type = state.get("report_type") or report.get("type", "lost")
    image_analysis = dict(state.get("image_analysis") or {})
    desc_profile = dict(state.get("description_profile") or {})

    opposite_type = "found" if report_type == "lost" else "lost"
    errors: list[str] = []

    try:
        db = get_database()
        candidates = (
            await db.items.find(
                {"type": opposite_type, "status": {"$ne": "recovered"}},
                {"imageEmbedding": 0, "textEmbedding": 0},
            )
            .sort("createdAt", -1)
            .to_list(length=25)
        )
    except Exception as exc:
        logger.exception("Matching Agent failed querying MongoDB candidates: %s", exc)
        return {
            "stage": "matching",
            "status": "failed",
            "matches": [],
            "errors": [f"Matching Agent DB query error: {exc}"],
            "trace": [
                {
                    "agent": "matching_agent",
                    "stage": "matching",
                    "status": "error",
                    "summary": str(exc),
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    # Optional Gemini LLM refinement when API key is configured
    gemini_by_id: dict[str, dict[str, Any]] = {}
    if candidates and get_settings().gemini_api_key.strip() and ObjectId.is_valid(report_item_id):
        try:
            source_doc = {**report, "_id": ObjectId(report_item_id)}
            gemini_evals = await run_multi_agent_matching(source_doc, candidates[:12])
            gemini_by_id = {ev["candidateId"]: ev for ev in gemini_evals}
        except Exception as exc:
            logger.info("Matching Agent Gemini refinement skipped, using deterministic multi-signal scoring (%s)", exc)
            errors.append(f"Matching Agent Gemini refinement fallback: {exc}")

    match_repo = MatchRepository(db)
    seen_pairs: set[tuple[str, str]] = set()
    persisted_matches: list[MatchCandidateResult] = []

    for candidate in candidates:
        cand_id = str(candidate["_id"])
        if cand_id == report_item_id:
            continue

        lost_id = report_item_id if report_type == "lost" else cand_id
        found_id = report_item_id if report_type == "found" else cand_id
        pair_key = (lost_id, found_id)
        if pair_key in seen_pairs:
            continue

        det = _score_candidate_deterministic(report, image_analysis, desc_profile, candidate)
        gem = gemini_by_id.get(cand_id)

        if gem:
            image_score = round((det["imageSimilarityScore"] + float(gem["visualScore"])) / 2.0, 2)
            text_score = round((det["textSimilarityScore"] + float(gem["visualScore"])) / 2.0, 2)
            location_score = round((det["locationScore"] + float(gem["contextScore"])) / 2.0, 2)
            date_score = det["dateSimilarityScore"]
            overall = round((det["overallMatchScore"] + int(gem["matchPercentage"])) / 2.0)
            attrs = list(dict.fromkeys(list(gem.get("matchedAttributes") or []) + det["matchedAttributes"]))[:4]
            reasoning = f"{gem.get('agentReasoning', '')} {OWNERSHIP_DISCLAIMER}".strip()
        else:
            image_score = det["imageSimilarityScore"]
            text_score = det["textSimilarityScore"]
            location_score = det["locationScore"]
            date_score = det["dateSimilarityScore"]
            overall = det["overallMatchScore"]
            attrs = det["matchedAttributes"]
            reasoning = det["agentReasoning"]

        if overall < MATCH_SCORE_THRESHOLD:
            continue

        seen_pairs.add(pair_key)

        # Atomic upsert prevents duplicate (lostItemId, foundItemId) records in MongoDB
        saved = await match_repo.upsert_match(
            lost_item_id=lost_id,
            found_item_id=found_id,
            image_similarity_score=image_score,
            text_similarity_score=text_score,
            location_score=location_score,
            date_similarity_score=date_score,
            overall_match_score=float(overall),
            matched_attributes=attrs,
            agent_reasoning=reasoning,
        )

        # Transition open items to 'matched' status
        await db.items.update_many(
            {"_id": {"$in": [ObjectId(lost_id), ObjectId(found_id)]}, "status": "open"},
            {"$set": {"status": "matched", "updatedAt": utc_now_iso()}},
        )

        persisted_matches.append(
            {
                "matchId": saved["id"],
                "lostItemId": lost_id,
                "foundItemId": found_id,
                "candidateItemId": cand_id,
                "candidateItemName": candidate.get("itemName", "Campus Item"),
                "imageSimilarityScore": image_score,
                "textSimilarityScore": text_score,
                "locationScore": location_score,
                "dateSimilarityScore": date_score,
                "overallMatchScore": overall,
                "matchedAttributes": attrs,
                "agentReasoning": reasoning,
                "ownershipProof": False,
            }
        )

    persisted_matches.sort(key=lambda m: m["overallMatchScore"], reverse=True)
    selected_match_id = persisted_matches[0]["matchId"] if persisted_matches else None

    return {
        "stage": "matching",
        "status": "running" if persisted_matches else "no_matches_found",
        "matches": persisted_matches,
        "selected_match_id": selected_match_id,
        "errors": errors,
        "trace": [
            {
                "agent": "matching_agent",
                "stage": "matching",
                "status": "ok",
                "summary": (
                    f"Evaluated {len(candidates)} opposite-type candidates; persisted "
                    f"{len(persisted_matches)} deduplicated match(es) above {MATCH_SCORE_THRESHOLD}%."
                ),
                "timestamp": utc_now_iso(),
            }
        ],
    }
