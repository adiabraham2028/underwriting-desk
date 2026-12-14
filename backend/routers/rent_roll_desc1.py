from __future__ import annotations
import uuid
from fastapi import APIRouter, Depends, HTTPException
from pydantic import AliasChoices, BaseModel, Field
from typing import Literal
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from config import settings
from database import get_db
from models.deal import Deal
from models.extraction import Extraction
from models.user import User
from routers.auth import get_current_user
from routers.deps import get_owned_deal
from services.llm_service import llm
from services.rent_roll_desc1 import (
    Desc1ValidationError,
    desc1_suggestions_for_deal_with_status,
    load_desc1_mapping,
    save_desc1_mapping,
    suggest_desc1_labels,
    unit_types_needing_desc1,
)
from services.rent_roll_unit_mix_export import build_rent_roll_export_blocks

router = APIRouter(tags=["rent-roll-desc1"])


class Desc1MappingBody(BaseModel):
    mapping: dict
    review_revision: str | None = None
    scope: Literal["project", "compatible"] = Field(
        default="project", validation_alias=AliasChoices("scope", "memory_scope")
    )


async def _get_deal(db: AsyncSession, deal_id: uuid.UUID, current_user: User) -> Deal:
    return await get_owned_deal(deal_id, current_user, db)


async def _latest_rent_roll_extraction(db: AsyncSession, deal_id: uuid.UUID) -> dict | None:
    result = await db.execute(
        select(Extraction)
        .where(Extraction.deal_id == deal_id, Extraction.document_type == "rent_roll")
        .order_by(Extraction.created_at.desc())
        .limit(1)
    )
    extraction = result.scalar_one_or_none()
    return extraction.extracted_data if extraction else None


async def _cached_claude_suggestions(db: AsyncSession, deal_id: uuid.UUID) -> dict:
    deal = await db.get(Deal, deal_id)
    cached = deal.desc1_claude_suggestions if deal else None
    if isinstance(cached, dict) and isinstance(cached.get("suggestions"), dict):
        return dict(cached["suggestions"])
    return {}


async def _build_worklist_body(db: AsyncSession, deal_id: uuid.UUID) -> dict:
    saved_mapping = await load_desc1_mapping(db, deal_id)
    ext = await _latest_rent_roll_extraction(db, deal_id)
    if ext is None:
        return {
            "deal_id": str(deal_id),
            "mapping": saved_mapping,
            "unit_types": [],
            "suggestions": {},
            "suggestion_sources": {},
        }
    candidates = unit_types_needing_desc1(ext, existing_mapping=None)
    heuristic_suggestions = suggest_desc1_labels(candidates)
    cached_ai_suggestions = await _cached_claude_suggestions(db, deal_id)
    suggestions = dict(heuristic_suggestions)
    suggestion_sources = {code: "heuristic" for code in heuristic_suggestions}
    for code, base in cached_ai_suggestions.items():
        if code not in suggestions:
            suggestions[code] = base
            suggestion_sources[code] = "ai"
    extras = {}
    if settings.LLM_PROVIDER == "local":
        from services.local_desc1_memory import saved_floor_plans, floor_plan_status

        extras = floor_plan_status(ext)
        remembered = await saved_floor_plans(db, deal_id, ext, saved_mapping)
        suggestions.update(remembered)
        suggestion_sources.update({code: "saved" for code in remembered})
    unit_types = []
    for row in candidates:
        code = row["unit_type"]
        unit_types.append(
            {
                **row,
                "desc1": saved_mapping.get(code),
                "suggestion": suggestions.get(code),
                "suggestion_source": suggestion_sources.get(code),
            }
        )
    return {
        **extras,
        "deal_id": str(deal_id),
        "mapping": saved_mapping,
        "unit_types": unit_types,
        "suggestions": suggestions,
        "suggestion_sources": suggestion_sources,
    }


@router.get("/deals/{deal_id}/rent-roll/desc1-mapping")
async def get_desc1_mapping(
    deal_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_deal(db, deal_id, current_user)
    return await _build_worklist_body(db, deal_id)


@router.put("/deals/{deal_id}/rent-roll/desc1-mapping")
async def put_desc1_mapping(
    deal_id: uuid.UUID,
    body: Desc1MappingBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_deal(db, deal_id, current_user)
    if not isinstance(body.mapping, dict):
        raise HTTPException(status_code=422, detail="mapping must be an object")
    for code, value in body.mapping.items():
        if not isinstance(value, str):
            raise HTTPException(
                status_code=422, detail=f"code {code!r}: Desc1 value {value!r} is not a string"
            )
    try:
        if settings.LLM_PROVIDER == "local":
            from services.local_desc1_memory import save_floor_plan_snapshot

            await save_floor_plan_snapshot(
                db, deal_id, body.mapping, body.review_revision, body.scope
            )
        await save_desc1_mapping(db, deal_id, body.mapping)
    except Desc1ValidationError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    await db.commit()
    return await _build_worklist_body(db, deal_id)


@router.post("/deals/{deal_id}/rent-roll/desc1-suggestions/refresh")
async def refresh_desc1_suggestions(
    deal_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_deal(db, deal_id, current_user)
    ext = await _latest_rent_roll_extraction(db, deal_id)
    ai_status = "not_needed"
    ai_error = None
    if ext is not None:
        candidates = unit_types_needing_desc1(ext, existing_mapping=None)
        if candidates:
            _, ai_status, ai_error = await desc1_suggestions_for_deal_with_status(
                db, deal_id, candidates, llm, refresh=True
            )
            await db.commit()
    body = await _build_worklist_body(db, deal_id)
    body["ai_status"] = ai_status
    body["ai_error"] = ai_error
    body["ai_unplaced_codes"] = sorted(
        (row["unit_type"] for row in body["unit_types"] if not row.get("suggestion"))
    )
    return body


@router.get("/deals/{deal_id}/rent-roll/export-blocks")
async def get_rent_roll_export_blocks(
    deal_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_deal(db, deal_id, current_user)
    ext = await _latest_rent_roll_extraction(db, deal_id)
    if ext is None:
        return {"rr_block": {"columns": [], "rows": []}, "mix_block": {"columns": [], "rows": []}}
    saved_mapping = await load_desc1_mapping(db, deal_id)
    rr_block, mix_block = build_rent_roll_export_blocks(ext, saved_mapping)
    return {"rr_block": rr_block, "mix_block": mix_block}
