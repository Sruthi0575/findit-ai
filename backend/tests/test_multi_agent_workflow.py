"""Automated pytest suite verifying the 7-agent LangGraph workflow, HITL gates, and MongoDB safeguards."""

from __future__ import annotations

import pytest
from bson import ObjectId
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.agents.nodes.matching_agent import matching_agent_node
from app.agents.nodes.recovery_agent import recovery_agent_node
from app.agents.workflow import build_findit_multi_agent_graph
from app.db import mongodb
from app.models.documents import utc_now_iso
from scripts.run_multi_agent_demo import _InMemoryDatabase


@pytest.fixture
def fake_db(monkeypatch):
    db = _InMemoryDatabase()
    monkeypatch.setattr(mongodb.mongo, "db", db)
    return db


async def _seed_matching_pair(db: _InMemoryDatabase):
    now = utc_now_iso()
    student_id = ObjectId()
    finder_id = ObjectId()
    admin_id = ObjectId()
    await db.users.insert_one({"_id": student_id, "fullName": "Maya Lin", "email": "maya@campus.edu", "role": "student"})
    await db.users.insert_one({"_id": admin_id, "fullName": "Admin Chen", "email": "admin@campus.edu", "role": "admin"})

    found_id = ObjectId()
    await db.items.insert_one(
        {
            "_id": found_id,
            "reportCode": "FND-10001",
            "userId": finder_id,
            "reportedBy": str(finder_id),
            "reporterName": "Noah Patel",
            "reporterEmail": "noah@campus.edu",
            "type": "found",
            "itemName": "Navy Blue Sony WH-1000XM5 Headphones",
            "description": "Found navy blue Sony wireless headphones inside a hard shell case at Science Library quiet zone.",
            "category": "Electronics",
            "location": "Science Library 2nd Floor",
            "dropoffLocation": "Library Circulation Desk",
            "date": "2026-12-09",
            "time": "11:00",
            "hiddenDetail": "Yellow tape around the USB-C charging cable inside the case pocket.",
            "visualIntelligence": {
                "primaryColor": "navy",
                "material": "plastic",
                "brandOrModel": "Sony WH-1000XM5",
                "distinctiveMarks": ["hard shell case", "navy earcups"],
                "visualSummary": "Navy blue Sony over-ear headphones in hard case.",
            },
            "status": "open",
            "createdAt": now,
            "updatedAt": now,
        }
    )

    lost_id = ObjectId()
    await db.items.insert_one(
        {
            "_id": lost_id,
            "reportCode": "LST-10002",
            "userId": student_id,
            "reportedBy": str(student_id),
            "reporterName": "Maya Lin",
            "reporterEmail": "maya@campus.edu",
            "type": "lost",
            "itemName": "Sony WH-1000XM5 Navy Headphones",
            "description": "Lost my navy blue Sony wireless headphones in their hard case on the 2nd floor of Science Library.",
            "category": "Electronics",
            "location": "Science Library 2nd Floor",
            "date": "2026-12-09",
            "time": "10:30",
            "status": "open",
            "createdAt": now,
            "updatedAt": now,
        }
    )
    return student_id, admin_id, lost_id, found_id


@pytest.mark.asyncio
async def test_full_hitl_approved_workflow_creates_recovery_record(fake_db):
    student_id, admin_id, lost_id, found_id = await _seed_matching_pair(fake_db)
    graph = build_findit_multi_agent_graph(MemorySaver())
    config = {"configurable": {"thread_id": "test-approved-1"}}

    # 1. Start workflow -> pauses at claimant answers gate
    res1 = await graph.ainvoke(
        {"workflow_id": "WF-1", "thread_id": "test-approved-1", "report_item_id": str(lost_id), "trace": [], "errors": [], "notifications_sent": []},
        config=config,
    )
    assert res1["status"] == "awaiting_claimant_answers"
    assert len(res1["matches"]) == 1
    assert res1["matches"][0]["ownershipProof"] is False
    assert len(res1["verification_questions"]) == 3

    # 2. Submit claimant answers -> pauses at human admin approval gate (never auto-approves)
    answers = [
        {"id": q["id"], "answer": "There is yellow tape wrapped around the USB-C charging cable inside the case pocket."}
        for q in res1["verification_questions"]
    ]
    res2 = await graph.ainvoke(Command(resume={"answers": answers}), config=config)
    assert res2["status"] == "awaiting_admin_approval"
    assert res2["verification_assessment"]["advisoryOnly"] is True
    assert res2["verification_assessment"]["requiresHumanApproval"] is True
    assert res2.get("recovery_record") is None

    # 3. Admin approves -> Notification + Recovery Agent runs
    res3 = await graph.ainvoke(
        Command(
            resume={
                "decision": "approved",
                "adminId": str(admin_id),
                "adminName": "Admin Chen",
                "adminNote": "Yellow tape detail matched physical cable.",
                "handoverLocation": "Library Circulation Desk",
            }
        ),
        config=config,
    )
    assert res3["status"] == "completed_recovered"
    assert res3["recovery_record"] is not None
    assert res3["recovery_record"]["handoverStatus"] == "ready_for_pickup"
    found_doc = await fake_db.items.find_one({"_id": found_id})
    assert found_doc["status"] == "recovered"


@pytest.mark.asyncio
async def test_hitl_rejection_skips_recovery_agent(fake_db):
    _student_id, admin_id, lost_id, found_id = await _seed_matching_pair(fake_db)
    graph = build_findit_multi_agent_graph(MemorySaver())
    config = {"configurable": {"thread_id": "test-rejected-1"}}

    res1 = await graph.ainvoke(
        {"workflow_id": "WF-2", "thread_id": "test-rejected-1", "report_item_id": str(lost_id), "trace": [], "errors": [], "notifications_sent": []},
        config=config,
    )
    answers = [{"id": q["id"], "answer": "Not sure, maybe a plain charger."} for q in res1["verification_questions"]]
    await graph.ainvoke(Command(resume={"answers": answers}), config=config)

    res3 = await graph.ainvoke(
        Command(
            resume={
                "decision": "rejected",
                "adminId": str(admin_id),
                "adminName": "Admin Chen",
                "adminNote": "Could not identify confidential item contents.",
            }
        ),
        config=config,
    )
    assert res3["status"] == "completed_rejected"
    assert res3.get("recovery_record") is None
    assert len(fake_db.recovery_records.docs) == 0
    found_doc = await fake_db.items.find_one({"_id": found_id})
    assert found_doc["status"] == "matched"


@pytest.mark.asyncio
async def test_no_matches_ends_cleanly_via_conditional_edge(fake_db):
    student_id = ObjectId()
    lost_id = ObjectId()
    await fake_db.items.insert_one(
        {
            "_id": lost_id,
            "reportCode": "LST-99999",
            "userId": student_id,
            "reportedBy": str(student_id),
            "reporterName": "Solo User",
            "reporterEmail": "solo@campus.edu",
            "type": "lost",
            "itemName": "Silver Graphing Calculator",
            "description": "Left silver graphing calculator in Math Annex 204.",
            "category": "Electronics",
            "location": "Math Annex 204",
            "date": "2026-12-09",
            "time": "09:00",
            "status": "open",
            "createdAt": utc_now_iso(),
            "updatedAt": utc_now_iso(),
        }
    )
    graph = build_findit_multi_agent_graph(MemorySaver())
    result = await graph.ainvoke(
        {"workflow_id": "WF-3", "thread_id": "test-nomatch-1", "report_item_id": str(lost_id), "trace": [], "errors": [], "notifications_sent": []},
        config={"configurable": {"thread_id": "test-nomatch-1"}},
    )
    assert result["status"] == "no_matches_found"
    assert result["matches"] == []
    assert result.get("claim_id") is None


@pytest.mark.asyncio
async def test_duplicate_matches_are_prevented(fake_db):
    _student_id, _admin_id, lost_id, _found_id = await _seed_matching_pair(fake_db)
    lost_doc = await fake_db.items.find_one({"_id": lost_id})
    state = {
        "report_item_id": str(lost_id),
        "report_type": "lost",
        "report": lost_doc,
        "image_analysis": {"status": "skipped"},
        "description_profile": {"keywords": ["sony", "navy", "headphones", "library"], "locationTokens": ["science", "library"]},
    }
    await matching_agent_node(state)
    await matching_agent_node(state)
    assert len(fake_db.matches.docs) == 1


@pytest.mark.asyncio
async def test_recovery_agent_blocks_unapproved_execution(fake_db):
    result = await recovery_agent_node({"claim_id": str(ObjectId()), "admin_review": {"status": "pending"}})
    assert result["status"] == "failed"
    assert any("human administrator approval" in err for err in result["errors"])
