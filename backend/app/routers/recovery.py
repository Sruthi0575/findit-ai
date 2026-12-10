from typing import Any, Literal

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.security import require_admin
from app.db.mongodb import get_database
from app.db.repositories import RecoveryRecordRepository

router = APIRouter(prefix="/recovery", tags=["Recovery Records"])


class UpdateHandoverRequest(BaseModel):
    handoverStatus: Literal["scheduled", "ready_for_pickup", "handed_over", "archived"]
    notes: str | None = Field(default=None, max_length=500)


@router.get("")
async def list_recovery_records(
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    repo = RecoveryRecordRepository(get_database())
    records = await repo.list_enriched()
    return {"records": records}


@router.patch("/{recovery_id}/handover")
async def update_handover_status(
    recovery_id: str,
    payload: UpdateHandoverRequest,
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    if not ObjectId.is_valid(recovery_id):
        raise HTTPException(status_code=400, detail="Invalid recovery record ID.")
    repo = RecoveryRecordRepository(get_database())
    updated = await repo.update_handover_status(
        recovery_id=recovery_id,
        handover_status=payload.handoverStatus,
        notes=payload.notes.strip() if payload.notes else None,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Recovery record not found.")
    return {"record": updated}
