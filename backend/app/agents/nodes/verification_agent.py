"""5. Verification Agent: generates ownership verification questions and evaluates evidence for admin review."""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any

from bson import ObjectId

from app.agents.state import FindItWorkflowState, VerificationAssessment
from app.core.config import get_settings
from app.db.mongodb import get_database
from app.db.repositories import ClaimRepository, parse_object_id
from app.models.documents import utc_now_iso
from app.services.ai_service import evaluate_ownership_claim, generate_verification_questions

logger = logging.getLogger("findit.agents.verification")


def _fallback_questions(lost_item: dict[str, Any], found_item: dict[str, Any]) -> list[str]:
    """Generate non-leading verification questions without ever disclosing found_item['hiddenDetail']."""
    category = found_item.get("category") or lost_item.get("category") or "item"
    return [
        f"Describe any unique marks, scratches, stickers, engravings, or accessories on this {category} that are not visible in the public summary.",
        "What specific contents, attachments, wallpaper/lock-screen, or inside markings would help campus security verify ownership?",
        f"Approximately when and where on campus did you last have this {category} before noticing it was missing?",
    ]


def _fallback_evaluate(
    lost_item: dict[str, Any],
    found_item: dict[str, Any],
    qa_list: list[dict[str, str]],
) -> dict[str, Any]:
    """Deterministic lexical overlap heuristic when Gemini API key is unavailable."""
    secret_clue = str(found_item.get("hiddenDetail") or "")
    reference_text = " ".join(
        [
            secret_clue,
            str(found_item.get("description") or ""),
            str((found_item.get("visualIntelligence") or {}).get("visualSummary") or ""),
            " ".join((found_item.get("visualIntelligence") or {}).get("distinctiveMarks") or []),
            str(found_item.get("location") or ""),
        ]
    ).lower()
    answer_text = " ".join(qa.get("answer", "") for qa in qa_list).lower()

    ref_tokens = {t for t in re.findall(r"[a-z0-9]{3,}", reference_text)}
    ans_tokens = {t for t in re.findall(r"[a-z0-9]{3,}", answer_text)}
    clue_tokens = {t for t in re.findall(r"[a-z0-9]{3,}", secret_clue.lower())}

    general_overlap = (len(ref_tokens & ans_tokens) / max(1, len(ref_tokens))) * 100.0
    clue_overlap = (len(clue_tokens & ans_tokens) / max(1, len(clue_tokens))) * 100.0 if clue_tokens else general_overlap
    confidence = max(15, min(95, round(0.6 * clue_overlap + 0.4 * general_overlap + 20)))

    assessment = (
        f"Claimant responses showed {confidence}% advisory alignment with recorded item traits and confidential notes. "
        "AI scoring is advisory only; a human campus administrator must verify physical identity and approve handover."
    )
    return {"confidence": confidence, "assessment": assessment}


async def verification_prepare_node(state: FindItWorkflowState) -> dict[str, Any]:
    """Prepare ownership verification questions and create/load the claim record for the top match."""
    matches = state.get("matches") or []
    selected_match_id = state.get("selected_match_id") or (matches[0]["matchId"] if matches else None)
    if not selected_match_id:
        return {
            "stage": "verification_prepare",
            "status": "no_matches_found",
            "trace": [
                {
                    "agent": "verification_agent",
                    "stage": "verification_prepare",
                    "status": "skipped",
                    "summary": "No match selected for ownership verification.",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    db = get_database()
    match_doc = await db.matches.find_one({"_id": ObjectId(selected_match_id)})
    if not match_doc:
        return {
            "stage": "verification_prepare",
            "status": "failed",
            "errors": [f"Verification Agent could not locate match {selected_match_id}."],
            "trace": [
                {
                    "agent": "verification_agent",
                    "stage": "verification_prepare",
                    "status": "error",
                    "summary": f"Match {selected_match_id} not found.",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    lost_item = await db.items.find_one({"_id": parse_object_id(match_doc["lostItemId"])})
    found_item = await db.items.find_one({"_id": parse_object_id(match_doc["foundItemId"])})
    if not lost_item or not found_item:
        return {
            "stage": "verification_prepare",
            "status": "failed",
            "errors": ["Verification Agent missing linked lost or found item."],
            "trace": [
                {
                    "agent": "verification_agent",
                    "stage": "verification_prepare",
                    "status": "error",
                    "summary": "Linked items missing from MongoDB.",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    # The claimant is always the owner of the lost item report
    claimant_id = str(lost_item.get("userId") or lost_item["reportedBy"])
    claimant_name = lost_item.get("reporterName", "Campus Student")
    claimant_email = lost_item.get("reporterEmail", "")

    existing_claim = await db.claims.find_one(
        {"matchId": ObjectId(selected_match_id), "userId": parse_object_id(claimant_id)}
    )
    if existing_claim:
        questions = list(existing_claim.get("questions") or [])
        claim_id = str(existing_claim["_id"])
    else:
        if get_settings().gemini_api_key.strip():
            try:
                question_strings = await generate_verification_questions(lost_item, found_item)
            except Exception as exc:
                logger.info("Verification Agent using deterministic fallback questions (%s)", exc)
                question_strings = _fallback_questions(lost_item, found_item)
        else:
            question_strings = _fallback_questions(lost_item, found_item)

        questions = [{"id": str(uuid.uuid4()), "question": q, "answer": ""} for q in question_strings]
        claim_repo = ClaimRepository(db)
        created = await claim_repo.create(
            user_id=claimant_id,
            claimant_name=claimant_name,
            claimant_email=claimant_email,
            match_id=selected_match_id,
            lost_item_id=str(lost_item["_id"]),
            found_item_id=str(found_item["_id"]),
            questions=questions,
        )
        claim_id = created["id"]
        await db.matches.update_one(
            {"_id": ObjectId(selected_match_id)},
            {"$set": {"status": "claim_initiated"}},
        )

    return {
        "stage": "verification_prepare",
        "status": "awaiting_claimant_answers",
        "selected_match_id": selected_match_id,
        "claim_id": claim_id,
        "claimant_user_id": claimant_id,
        "verification_questions": questions,
        "trace": [
            {
                "agent": "verification_agent",
                "stage": "verification_prepare",
                "status": "ok",
                "summary": (
                    f"Prepared {len(questions)} ownership verification questions for claim {claim_id} "
                    "(confidential finder notes protected)."
                ),
                "timestamp": utc_now_iso(),
            }
        ],
    }


async def verification_evaluate_node(state: FindItWorkflowState) -> dict[str, Any]:
    """Evaluate claimant answers and route to Human-in-the-Loop Administrator review (never auto-approve)."""
    claim_id = state.get("claim_id")
    submitted_answers = state.get("claimant_answers") or []
    if not claim_id or not ObjectId.is_valid(claim_id):
        return {
            "stage": "verification_evaluate",
            "status": "failed",
            "errors": ["Missing valid claim_id for Verification Agent evaluation."],
            "trace": [
                {
                    "agent": "verification_agent",
                    "stage": "verification_evaluate",
                    "status": "error",
                    "summary": "Missing valid claim_id.",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    db = get_database()
    claim = await db.claims.find_one({"_id": ObjectId(claim_id)})
    if not claim:
        return {
            "stage": "verification_evaluate",
            "status": "failed",
            "errors": [f"Claim {claim_id} not found in MongoDB."],
            "trace": [
                {
                    "agent": "verification_agent",
                    "stage": "verification_evaluate",
                    "status": "error",
                    "summary": f"Claim {claim_id} not found.",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    answer_map = {str(a.get("id", "")): str(a.get("answer", "")).strip()[:600] for a in submitted_answers}
    updated_questions: list[dict[str, str]] = []
    for idx, q in enumerate(claim.get("questions") or []):
        ans = answer_map.get(q["id"])
        if not ans and idx < len(submitted_answers):
            ans = str(submitted_answers[idx].get("answer", "")).strip()[:600]
        updated_questions.append({"id": q["id"], "question": q["question"], "answer": ans or ""})

    lost_item = await db.items.find_one({"_id": parse_object_id(claim["lostItemId"])})
    found_item = await db.items.find_one({"_id": parse_object_id(claim["foundItemId"])})
    if not lost_item or not found_item:
        return {
            "stage": "verification_evaluate",
            "status": "failed",
            "errors": ["Associated lost/found items missing during claim evaluation."],
            "trace": [
                {
                    "agent": "verification_agent",
                    "stage": "verification_evaluate",
                    "status": "error",
                    "summary": "Linked items missing.",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    if get_settings().gemini_api_key.strip():
        try:
            evaluation = await evaluate_ownership_claim(lost_item, found_item, updated_questions)
        except Exception as exc:
            logger.info("Verification Agent using deterministic evaluation fallback (%s)", exc)
            evaluation = _fallback_evaluate(lost_item, found_item, updated_questions)
    else:
        evaluation = _fallback_evaluate(lost_item, found_item, updated_questions)

    now = utc_now_iso()
    await db.claims.update_one(
        {"_id": ObjectId(claim_id)},
        {
            "$set": {
                "questions": updated_questions,
                "aiConfidence": int(evaluation["confidence"]),
                "aiAssessment": str(evaluation["assessment"]),
                "verificationStatus": "ai_scored",
                "adminReviewStatus": "pending",
                "status": "pending_review",
                "updatedAt": now,
            }
        },
    )
    await db.items.update_many(
        {"_id": {"$in": [lost_item["_id"], found_item["_id"]]}},
        {"$set": {"status": "claim_pending", "updatedAt": now}},
    )

    assessment_payload: VerificationAssessment = {
        "claimId": claim_id,
        "claimCode": claim.get("claimCode", ""),
        "aiConfidence": int(evaluation["confidence"]),
        "aiAssessment": str(evaluation["assessment"]),
        "advisoryOnly": True,
        "requiresHumanApproval": True,
    }

    return {
        "stage": "verification_evaluate",
        "status": "awaiting_admin_approval",
        "verification_questions": updated_questions,
        "verification_assessment": assessment_payload,
        "admin_review": {"status": "pending"},
        "trace": [
            {
                "agent": "verification_agent",
                "stage": "verification_evaluate",
                "status": "ok",
                "summary": (
                    f"Scored claim {claim.get('claimCode')} at {assessment_payload['aiConfidence']}% "
                    "(advisory only — awaiting human administrator approval)."
                ),
                "timestamp": utc_now_iso(),
            }
        ],
    }
