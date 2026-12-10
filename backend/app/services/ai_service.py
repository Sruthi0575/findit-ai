import asyncio
import json
import os
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from app.core.config import get_settings
from app.models.documents import utc_now_iso

GEMINI_MODEL = "gemini-4-hydrogen"


def _get_client() -> genai.Client:
    settings = get_settings()
    if not settings.gemini_api_key or not settings.gemini_api_key.strip():
        raise RuntimeError("GEMINI_API_KEY is not configured in the backend environment.")
    return genai.Client(api_key=settings.gemini_api_key.strip())


def _load_item_image_part(item: dict[str, Any]) -> types.Part | None:
    image_url = item.get("imageUrl")
    mime_type = item.get("imageMimeType")
    if not image_url or not mime_type:
        return None
    upload_dir = get_settings().get_upload_path()
    safe_name = Path(image_url).name
    resolved = (upload_dir / safe_name).resolve()
    if not str(resolved).startswith(str(upload_dir) + os.sep) or not resolved.is_file():
        return None
    return types.Part.from_bytes(data=resolved.read_bytes(), mime_type=mime_type)


def _analyze_sync(
    item_name: str,
    description: str,
    category: str,
    location: str,
    image_bytes: bytes | None,
    image_mime_type: str | None,
) -> dict[str, Any]:
    client = _get_client()
    contents: list[Any] = []
    if image_bytes and image_mime_type:
        contents.append(types.Part.from_bytes(data=image_bytes, mime_type=image_mime_type))

    contents.append(
        f"""You are the FindIt AI Image Intelligence Agent for a university campus Lost & Found system.
Analyze the uploaded item photo (if provided) and report details below, returning factual visual attributes as JSON:
Item Name: {item_name}
Category: {category}
Campus Location: {location}
Description: {description}

JSON keys required:
- primaryColor (string)
- brandOrModel (string)
- distinctiveMarks (array of up to 4 short strings)
- material (string)
- visualSummary (concise one-sentence factual summary)"""
    )

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=contents,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    parsed = json.loads((response.text or "{}").strip())
    return {
        "primaryColor": parsed.get("primaryColor", "Unspecified"),
        "brandOrModel": parsed.get("brandOrModel", "Unspecified"),
        "distinctiveMarks": list(parsed.get("distinctiveMarks", []))[:4],
        "material": parsed.get("material", "Unspecified"),
        "visualSummary": parsed.get("visualSummary", description),
        "analyzedAt": utc_now_iso(),
    }


async def analyze_item_with_vision_agent(
    item_name: str,
    description: str,
    category: str,
    location: str,
    image_bytes: bytes | None = None,
    image_mime_type: str | None = None,
) -> dict[str, Any]:
    return await asyncio.to_thread(
        _analyze_sync, item_name, description, category, location, image_bytes, image_mime_type
    )


def _match_sync(source_item: dict[str, Any], candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not candidates:
        return []
    client = _get_client()
    contents: list[Any] = []

    src_part = _load_item_image_part(source_item)
    if src_part:
        contents.append(f"Reference {source_item['type'].upper()} image ({source_item['reportCode']}):")
        contents.append(src_part)

    for candidate in candidates[:4]:
        cand_part = _load_item_image_part(candidate)
        if cand_part:
            contents.append(f"Candidate {candidate['type'].upper()} image ({candidate['id']}):")
            contents.append(cand_part)

    candidate_summaries = [
        {
            "candidateId": str(c["_id"]),
            "reportCode": c["reportCode"],
            "type": c["type"],
            "itemName": c["itemName"],
            "category": c["category"],
            "description": c["description"],
            "location": c["location"],
            "date": c["date"],
            "time": c["time"],
            "visualIntelligence": c.get("visualIntelligence"),
        }
        for c in candidates[:12]
    ]

    contents.append(
        f"""You are the FindIt AI Multi-Agent Matching Coordinator (Vision Agent + Campus Context Agent).
Compare the reference {source_item['type'].upper()} item against each candidate item and return a JSON array of matches with matchPercentage >= 35.

Reference Report:
{json.dumps({
    "id": str(source_item["_id"]),
    "reportCode": source_item["reportCode"],
    "itemName": source_item["itemName"],
    "category": source_item["category"],
    "description": source_item["description"],
    "location": source_item["location"],
    "date": source_item["date"],
    "time": source_item["time"],
    "visualIntelligence": source_item.get("visualIntelligence"),
})}

Candidates:
{json.dumps(candidate_summaries)}

Return JSON array of objects with keys:
candidateId (string), matchPercentage (int 0-100), visualScore (int 0-100), contextScore (int 0-100), matchedAttributes (list of up to 4 strings), agentReasoning (string)."""
    )

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=contents,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    results = json.loads((response.text or "[]").strip())
    valid_ids = {str(c["_id"]) for c in candidates}
    filtered: list[dict[str, Any]] = []
    for entry in results if isinstance(results, list) else []:
        cid = str(entry.get("candidateId", ""))
        score = int(entry.get("matchPercentage", 0))
        if cid in valid_ids and score >= 35:
            filtered.append(
                {
                    "candidateId": cid,
                    "matchPercentage": max(0, min(100, score)),
                    "visualScore": max(0, min(100, int(entry.get("visualScore", score)))),
                    "contextScore": max(0, min(100, int(entry.get("contextScore", score)))),
                    "matchedAttributes": list(entry.get("matchedAttributes", []))[:4],
                    "agentReasoning": str(entry.get("agentReasoning", "Visual and campus context alignment.")),
                }
            )
    return filtered


async def run_multi_agent_matching(
    source_item: dict[str, Any], candidates: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    return await asyncio.to_thread(_match_sync, source_item, candidates)


def _generate_questions_sync(lost_item: dict[str, Any], found_item: dict[str, Any]) -> list[str]:
    client = _get_client()
    prompt = f"""You are the FindIt AI Ownership Verification Agent.
Generate exactly 3 clear, specific ownership verification questions to verify the student claiming this item.
NEVER reveal the Finder Confidential Note verbatim in the questions.

Lost Item: {lost_item['itemName']} ({lost_item['category']}) - {lost_item['description']}
Found Item: {found_item['itemName']} ({found_item['category']}) - {found_item['description']}
Found Visual Analysis: {json.dumps(found_item.get('visualIntelligence'))}
Finder Confidential Note (DO NOT REVEAL): {found_item.get('hiddenDetail') or 'None provided'}

Return JSON object: {{"questions": ["q1", "q2", "q3"]}}"""

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    parsed = json.loads((response.text or "{}").strip())
    questions = parsed.get("questions", [])
    if not isinstance(questions, list) or len(questions) == 0:
        raise RuntimeError("Verification Agent returned no questions.")
    return [str(q) for q in questions[:3]]


async def generate_verification_questions(
    lost_item: dict[str, Any], found_item: dict[str, Any]
) -> list[str]:
    return await asyncio.to_thread(_generate_questions_sync, lost_item, found_item)


def _evaluate_claim_sync(
    lost_item: dict[str, Any],
    found_item: dict[str, Any],
    qa_list: list[dict[str, str]],
) -> dict[str, Any]:
    client = _get_client()
    qa_text = "\n\n".join(
        f"Q{idx + 1}: {qa['question']}\nA{idx + 1}: {qa['answer']}"
        for idx, qa in enumerate(qa_list)
    )
    prompt = f"""You are the FindIt AI Ownership Verification Evaluator assisting a campus administrator.
Evaluate whether the claimant's answers prove ownership of the found item.

Found Item: {found_item['itemName']} ({found_item['category']})
Found Description: {found_item['description']}
Found Visual Analysis: {json.dumps(found_item.get('visualIntelligence'))}
Finder Confidential Detail: {found_item.get('hiddenDetail') or 'None provided'}

Claimant Lost Report: {lost_item['itemName']} - {lost_item['description']}
Claimant Q&A:
{qa_text}

Return JSON object: {{"confidence": <int 0-100>, "assessment": "<2 concise objective sentences>"}}"""

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    parsed = json.loads((response.text or "{}").strip())
    return {
        "confidence": max(0, min(100, int(parsed.get("confidence", 50)))),
        "assessment": str(parsed.get("assessment", "Responses recorded for administrative review.")),
    }


async def evaluate_ownership_claim(
    lost_item: dict[str, Any],
    found_item: dict[str, Any],
    qa_list: list[dict[str, str]],
) -> dict[str, Any]:
    return await asyncio.to_thread(_evaluate_claim_sync, lost_item, found_item, qa_list)
