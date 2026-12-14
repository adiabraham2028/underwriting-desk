import asyncio
from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy import select
from models.classification import ClassificationSession, ClassificationSessionItem
from models.expense_comp import ExpenseComp
from models.extraction import Extraction
from services.classification_memory import effective_scope, remember_choices
from services.t12_profiles import for_session
from services.model_populator import build_t12_extraction_from_session, repopulate_model
from services.seed_classifications import THE_21_CATEGORIES

_review_lock = asyncio.Lock()


async def _current_items(db, session):
    latest_id = await db.scalar(
        select(ClassificationSession.id)
        .where(ClassificationSession.deal_id == session.deal_id)
        .order_by(ClassificationSession.created_at.desc())
        .limit(1)
    )
    if latest_id != session.id:
        raise HTTPException(
            409, "A newer T12 is available. Refresh before changing classifications."
        )
    return list(
        await db.scalars(
            select(ClassificationSessionItem)
            .where(ClassificationSessionItem.session_id == session.id)
            .order_by(ClassificationSessionItem.display_order)
        )
    )


def _recount(session, items):
    if any((not item.final_category for item in items)):
        session.status = "pending_review"
        session.approved_by = session.approved_at = None
    pending = sum(
        (
            not item.final_category or (session.status != "applied" and item.match_type == "ai_low")
            for item in items
        )
    )
    session.total_line_items = len(items)
    session.human_corrected = sum((item.was_corrected for item in items))
    session.needs_review = pending
    session.auto_accepted = len(items) - pending
    if session.status != "applied":
        session.status = "pending_review" if pending else "approved"


async def _refresh(db, deal, session, items, user_id, *, editing):
    month_labels = next((list(i.monthly_values) for i in items if i.monthly_values), [])
    data = build_t12_extraction_from_session(items, month_labels)
    extraction = await db.scalar(
        select(Extraction)
        .where(
            Extraction.deal_id == deal.id,
            Extraction.document_id == session.document_id,
            Extraction.document_type == "t12",
        )
        .order_by(Extraction.created_at.desc())
        .limit(1)
    )
    if extraction:
        extraction.extracted_data = {
            **extraction.extracted_data,
            **data,
            "classified_items_count": len(data["line_items"]),
            "unclassified_items": [
                {
                    "name": i.line_item_name,
                    "account_code": i.account_code,
                    "monthly_values": i.monthly_values,
                    "trailing_total": i.trailing_total,
                }
                for i in items
                if not i.final_category
            ],
        }
    comp = await db.scalar(
        select(ExpenseComp)
        .where(
            ExpenseComp.deal_id == deal.id,
            ExpenseComp.source == "deal",
            ExpenseComp.tenant_id == session.tenant_id,
        )
        .order_by(ExpenseComp.created_at.desc())
        .limit(1)
    )
    if comp:
        comp.num_units = deal.total_units
        comp.metrics = data["trailing_totals"]
        comp.metrics_per_unit_yr = (
            {k: round(v / comp.num_units, 2) for k, v in comp.metrics.items()}
            if comp.num_units
            else {}
        )
        comp.metrics_per_unit_mo = {
            k: round(v / 12, 2) for k, v in comp.metrics_per_unit_yr.items()
        }
    deal.last_updated = datetime.now(timezone.utc)
    await db.flush()
    await repopulate_model(deal.id, db, user_id, refresh_active=editing)


async def change_category(db, deal, user_id, item_id, body, *, session_id=None):
    if body.final_category and body.final_category not in THE_21_CATEGORIES:
        raise HTTPException(422, "Choose a supported T12 category or Unclassified.")
    async with _review_lock:
        item = await db.get(ClassificationSessionItem, item_id)
        if not item or (session_id is not None and item.session_id != session_id):
            raise HTTPException(404, "Item not found")
        session = await db.get(ClassificationSession, item.session_id)
        if not session or session.deal_id != deal.id or session.tenant_id != deal.created_by:
            raise HTTPException(404, "Item not found")
        items = await _current_items(db, session)
        item.final_category = body.final_category
        item.match_type = "human_override"
        item.was_corrected = body.final_category != item.ai_suggested_category
        profile = await for_session(db, session.id)
        scope = effective_scope(body.scope, profile)
        await remember_choices(
            db, session, items, [item], user_id, body.override_reason, profile, scope
        )
        _recount(session, items)
        await _refresh(db, deal, session, items, user_id, editing=True)
        await db.commit()
    return {
        "ok": True,
        "item_id": str(item_id),
        "final_category": item.final_category,
        "scope": scope if item.final_category else None,
    }


async def apply_review(
    db, deal, user_id, session_id, *, high_only=False, remember_reviewed=False, scope="compatible"
):
    async with _review_lock:
        session = await db.get(ClassificationSession, session_id)
        if not session or session.deal_id != deal.id or session.tenant_id != deal.created_by:
            raise HTTPException(404, "Session not found")
        items = await _current_items(db, session)
        if high_only:
            _recount(session, items)
            count = sum(
                (
                    i.match_type in {"exact_known", "ai_high"} and bool(i.final_category)
                    for i in items
                )
            )
            await db.commit()
            return {"ok": True, "accepted_count": count, "remaining_review": session.needs_review}
        if not items or any((i.final_category not in THE_21_CATEGORIES for i in items)):
            raise HTTPException(422, "Assign a category to every row before applying the model.")
        profile = await for_session(db, session.id)
        scope = effective_scope(scope, profile)
        if session.status != "applied":
            if remember_reviewed:
                selected = [
                    i
                    for i in items
                    if i.match_type in ("ai_high", "ai_low") and i.ai_confidence > 0.3
                ]
                for item in selected:
                    item.match_type = "human_override"
                await remember_choices(
                    db, session, items, selected, user_id, "Confirmed during review", profile, scope
                )
            session.status = "applied"
            session.approved_at = datetime.now(timezone.utc)
            session.approved_by = user_id
            _recount(session, items)
            await _refresh(db, deal, session, items, user_id, editing=False)
            await db.commit()
    return {"ok": True, "session_id": str(session_id), "status": "applied"}
