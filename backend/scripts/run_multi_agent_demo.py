"""Executable end-to-end demonstration of the FindIt AI 7-agent LangGraph workflow.

Usage:
    # Run against live MongoDB configured in backend/.env:
    python scripts/run_multi_agent_demo.py --mongo

    # Run self-contained with an async in-memory MongoDB shim (no local DB required):
    python scripts/run_multi_agent_demo.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

# Ensure backend/ is on sys.path when invoked from repo root or backend/
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from bson import ObjectId
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.agents.workflow import build_findit_multi_agent_graph
from app.db import mongodb
from app.models.documents import utc_now_iso


class _InMemoryCursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = list(docs)

    def sort(self, field: str, direction: int = 1) -> "_InMemoryCursor":
        self._docs.sort(key=lambda d: str(d.get(field, "")), reverse=(direction < 0))
        return self

    async def to_list(self, length: int = 100) -> list[dict[str, Any]]:
        return self._docs[:length]


class _InMemoryCollection:
    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []

    @staticmethod
    def _matches(doc: dict[str, Any], query: dict[str, Any]) -> bool:
        for key, val in query.items():
            if key == "$or":
                if not any(_InMemoryCollection._matches(doc, sub) for sub in val):
                    return False
                continue
            actual = doc.get(key)
            if isinstance(val, dict):
                if "$ne" in val and actual == val["$ne"]:
                    return False
                if "$in" in val and actual not in val["$in"]:
                    return False
            elif actual != val:
                return False
        return True

    async def insert_one(self, doc: dict[str, Any]) -> Any:
        stored = dict(doc)
        stored.setdefault("_id", ObjectId())
        self.docs.append(stored)
        return type("InsertResult", (), {"inserted_id": stored["_id"]})()

    async def find_one(self, query: dict[str, Any], _projection: dict[str, Any] | None = None) -> dict[str, Any] | None:
        for doc in self.docs:
            if self._matches(doc, query):
                return dict(doc)
        return None

    def find(self, query: dict[str, Any] | None = None, _projection: dict[str, Any] | None = None) -> _InMemoryCursor:
        q = query or {}
        return _InMemoryCursor([dict(d) for d in self.docs if self._matches(d, q)])

    async def update_one(self, query: dict[str, Any], update: dict[str, Any], upsert: bool = False) -> None:
        for doc in self.docs:
            if self._matches(doc, query):
                if "$set" in update:
                    doc.update(update["$set"])
                return
        if upsert:
            created = dict(query)
            created.setdefault("_id", ObjectId())
            created.update(update.get("$setOnInsert", {}))
            created.update(update.get("$set", {}))
            self.docs.append(created)

    async def update_many(self, query: dict[str, Any], update: dict[str, Any]) -> None:
        for doc in self.docs:
            if self._matches(doc, query) and "$set" in update:
                doc.update(update["$set"])

    async def find_one_and_update(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        upsert: bool = False,
        return_document: Any = True,
    ) -> dict[str, Any] | None:
        for doc in self.docs:
            if self._matches(doc, query):
                if "$set" in update:
                    doc.update(update["$set"])
                return dict(doc)
        if upsert:
            created: dict[str, Any] = {"_id": ObjectId()}
            created.update(update.get("$setOnInsert", {}))
            created.update(update.get("$set", {}))
            self.docs.append(created)
            return dict(created)
        return None


class _InMemoryDatabase:
    def __init__(self) -> None:
        self.users = _InMemoryCollection()
        self.items = _InMemoryCollection()
        self.matches = _InMemoryCollection()
        self.claims = _InMemoryCollection()
        self.notifications = _InMemoryCollection()
        self.recovery_records = _InMemoryCollection()
        self.agent_workflows = _InMemoryCollection()


async def run_demo(use_live_mongo: bool = False) -> None:
    if use_live_mongo:
        await mongodb.connect_to_mongo()
        db = mongodb.get_database()
    else:
        db = _InMemoryDatabase()
        mongodb.mongo.db = db  # type: ignore[assignment]

    now = utc_now_iso()
    student_id = ObjectId()
    finder_id = ObjectId()
    admin_id = ObjectId()

    await db.users.insert_one(
        {
            "_id": student_id,
            "fullName": "Aisha Verma",
            "email": "aisha.verma@campus.edu",
            "role": "student",
            "createdAt": now,
        }
    )
    await db.users.insert_one(
        {
            "_id": admin_id,
            "fullName": "Officer Marcus Reed",
            "email": "security.admin@campus.edu",
            "role": "admin",
            "createdAt": now,
        }
    )

    found_item_id = ObjectId()
    await db.items.insert_one(
        {
            "_id": found_item_id,
            "reportCode": "FND-54120",
            "userId": finder_id,
            "reportedBy": str(finder_id),
            "reporterName": "Liam Brooks",
            "reporterEmail": "liam.brooks@campus.edu",
            "type": "found",
            "itemName": "Matte Black Hydro Flask Water Bottle",
            "description": "Found a matte black insulated steel water bottle with a robotics club sticker on the third floor of Engineering Hall.",
            "category": "Water Bottles & Gear",
            "location": "Engineering Hall 3rd Floor",
            "dropoffLocation": "Engineering Security Desk",
            "date": "2026-12-09",
            "time": "14:20",
            "hiddenDetail": "Engraved initials AV on the bottom base ring and a small dent near the straw lid.",
            "visualIntelligence": {
                "primaryColor": "black",
                "material": "steel",
                "brandOrModel": "Hydro Flask",
                "distinctiveMarks": ["robotics club sticker", "matte finish"],
                "visualSummary": "Matte black steel water bottle with robotics sticker.",
            },
            "status": "open",
            "createdAt": now,
            "updatedAt": now,
        }
    )

    lost_item_id = ObjectId()
    await db.items.insert_one(
        {
            "_id": lost_item_id,
            "reportCode": "LST-88214",
            "userId": student_id,
            "reportedBy": str(student_id),
            "reporterName": "Aisha Verma",
            "reporterEmail": "aisha.verma@campus.edu",
            "type": "lost",
            "itemName": "Black Hydro Flask Bottle",
            "description": "Left my black steel Hydro Flask water bottle with a robotics sticker near the study tables in Engineering Hall.",
            "category": "Water Bottles & Gear",
            "location": "Engineering Hall 3rd Floor",
            "date": "2026-12-09",
            "time": "13:45",
            "status": "open",
            "createdAt": now,
            "updatedAt": now,
        }
    )

    graph = build_findit_multi_agent_graph(MemorySaver())
    thread_id = f"DEMO-{ObjectId()}"
    config = {"configurable": {"thread_id": thread_id}}

    print("\n=== STEP 1: Launch 7-Agent LangGraph Workflow (Intake -> Image -> Description -> Match -> Notify -> Verify Prep) ===")
    step1 = await graph.ainvoke(
        {
            "workflow_id": thread_id,
            "thread_id": thread_id,
            "report_item_id": str(lost_item_id),
            "submitted_by_user_id": str(student_id),
            "trace": [],
            "errors": [],
            "notifications_sent": [],
        },
        config=config,
    )
    print(f"Stage: {step1['stage']} | Status: {step1['status']} | Matches Found: {len(step1.get('matches', []))}")
    if step1.get("matches"):
        top = step1["matches"][0]
        print(
            f"Top Match: {top['overallMatchScore']}% "
            f"(img={top['imageSimilarityScore']}, text={top['textSimilarityScore']}, "
            f"loc={top['locationScore']}, date={top['dateSimilarityScore']}, ownershipProof={top['ownershipProof']})"
        )

    questions = step1.get("verification_questions", [])
    print(f"Paused at HITL Checkpoint 1 with {len(questions)} verification questions.")

    print("\n=== STEP 2: Resume with Claimant Ownership Verification Answers ===")
    answers = [
        {"id": questions[0]["id"], "answer": "It has my engraved initials AV on the bottom base ring and a small dent near the straw lid."},
        {"id": questions[1]["id"], "answer": "There is a campus robotics club sticker on the side and a black straw cap."},
        {"id": questions[2]["id"], "answer": "I last had it around 1:45 PM at the Engineering Hall 3rd floor study tables."},
    ]
    step2 = await graph.ainvoke(Command(resume={"answers": answers}), config=config)
    assessment = step2.get("verification_assessment", {})
    print(
        f"Stage: {step2['stage']} | Status: {step2['status']} | "
        f"Advisory AI Alignment: {assessment.get('aiConfidence')}% | Requires Human Approval: {assessment.get('requiresHumanApproval')}"
    )

    print("\n=== STEP 3: Resume with Human Administrator Approval -> Notification -> Recovery Agent ===")
    step3 = await graph.ainvoke(
        Command(
            resume={
                "decision": "approved",
                "adminId": str(admin_id),
                "adminName": "Officer Marcus Reed",
                "adminNote": "Claimant verified initials AV and lid dent matching physical item.",
                "handoverLocation": "Engineering Security Desk",
            }
        ),
        config=config,
    )
    print(f"Final Stage: {step3['stage']} | Final Status: {step3['status']}")
    print("Recovery Record:", json.dumps(step3.get("recovery_record"), indent=2))
    print("\nAgent Execution Trace:")
    for evt in step3.get("trace", []):
        print(f"  - [{evt['agent']}] ({evt['stage']}): {evt['summary']}")

    if use_live_mongo:
        await mongodb.close_mongo_connection()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run FindIt AI LangGraph multi-agent demo.")
    parser.add_argument("--mongo", action="store_true", help="Use live MongoDB from backend/.env instead of in-memory shim.")
    args = parser.parse_args()
    asyncio.run(run_demo(use_live_mongo=args.mongo))


if __name__ == "__main__":
    main()
