import uuid
import logging
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from config import settings
from database import get_db
from models.classification import LineItemClassification
from models.user import User
from routers.auth import get_current_user, get_tenant_id
from schemas.classification import (
    LineItemClassificationOut,
    KnowledgeBaseStatsOut,
    ScopeMappingRequest,
)
from services.seed_classifications import SEED_GL, SEED_NAMES, normalize, gate_account_code

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/my/classifications", tags=["knowledge-base"])


@router.get("", response_model=list[LineItemClassificationOut])
async def list_classifications(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    learned_only: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tenant_id = get_tenant_id(current_user)
    query = select(LineItemClassification).where(LineItemClassification.tenant_id == tenant_id)
    if learned_only:
        query = query.where(LineItemClassification.classification_source == "human")
    local = settings.LLM_PROVIDER == "local"
    if local:
        from models.deal import Deal
        from models.local_t12 import T12MemoryScope, T12Profile

        query = (
            query.add_columns(T12MemoryScope, T12Profile.description, Deal.name)
            .outerjoin(
                T12MemoryScope, T12MemoryScope.classification_id == LineItemClassification.id
            )
            .outerjoin(T12Profile, T12Profile.id == T12MemoryScope.profile_id)
            .outerjoin(
                Deal, (Deal.id == LineItemClassification.deal_id) & (Deal.created_by == tenant_id)
            )
        )
    result = await db.execute(
        query.order_by(
            LineItemClassification.assigned_category,
            LineItemClassification.original_line_item,
            LineItemClassification.id,
        )
        .offset(skip)
        .limit(limit)
    )
    if local:
        return [_output(*record) for record in result]
    return [LineItemClassificationOut.model_validate(c) for c in result.scalars().all()]


def _output(row, policy, context, project_name):
    output = LineItemClassificationOut.model_validate(row)
    output.project_name = project_name
    if row.classification_source == "human":
        output.context = context
        if policy is None or (policy.scope == "project" and (not row.deal_id)):
            output.scope = "unscoped"
        else:
            output.scope = policy.scope
    return output


@router.patch("/{classification_id}", response_model=LineItemClassificationOut)
async def scope_classification(
    classification_id: uuid.UUID,
    body: ScopeMappingRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if settings.LLM_PROVIDER != "local":
        raise HTTPException(404, "Not found")
    from models.local_t12 import T12MemoryScope
    from routers.deps import get_owned_deal
    from services.classification_memory import effective_scope, project_rows
    from services.classification_review import _review_lock
    from services.t12_profiles import target_context, code_key
    from services.seed_classifications import THE_21_CATEGORIES

    owner = get_tenant_id(current_user)
    async with _review_lock:
        deal = await get_owned_deal(body.deal_id, current_user, db)
        row = await db.get(LineItemClassification, classification_id)
        if not row or row.tenant_id != owner or row.classification_source != "human":
            raise HTTPException(404, "Saved category not found.")
        if not normalize(row.original_line_item) or row.assigned_category not in THE_21_CATEGORIES:
            raise HTTPException(422, "Review this item directly on the T12.")
        profile, codes = await target_context(db, deal.id)
        key = normalize(row.original_line_item)
        matches = codes.get(key, set())
        if len(matches) > 1:
            raise HTTPException(
                409, "This name has several accounts. Select its category on the target T12."
            )
        if not matches:
            profile = None
        code = next(iter(matches), None)
        existing = await project_rows(db, owner, deal.id)
        if any((m.id != row.id for m, _ in existing[key, code_key(code)])):
            raise HTTPException(
                409,
                "This project already has a saved category for this item. Review it there first.",
            )
        policy = await db.get(T12MemoryScope, row.id)
        if policy is None:
            policy = T12MemoryScope(classification_id=row.id)
            db.add(policy)
        policy.scope = effective_scope(body.scope, profile)
        policy.profile_id = profile.id if profile else None
        policy.code_hash = code_key(code)
        row.normalized_line_item = key
        row.account_code = gate_account_code(code)
        row.source_format = "desk_gl" if row.account_code else "broker"
        row.deal_id = deal.id
        row.confirmed_by = current_user.id
        row.confirmed_at = datetime.now(timezone.utc)
        await db.commit()
        return _output(row, policy, profile.description if profile else None, deal.name)


@router.post("/seed")
async def reseed_classifications(
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)
):
    tenant_id = get_tenant_id(current_user)
    added = 0
    now = datetime.now(timezone.utc)
    for code, category in SEED_GL.items():
        existing = await db.execute(
            select(LineItemClassification)
            .where(
                LineItemClassification.tenant_id == tenant_id,
                LineItemClassification.account_code == code,
            )
            .limit(1)
        )
        if not existing.scalar_one_or_none():
            db.add(
                LineItemClassification(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    original_line_item=code,
                    normalized_line_item=code,
                    source_format="desk_gl",
                    account_code=gate_account_code(code),
                    assigned_category=category,
                    confidence=1.0,
                    classification_source="seed",
                    created_at=now,
                )
            )
            added += 1
    for norm_name, category in SEED_NAMES.items():
        existing = await db.execute(
            select(LineItemClassification)
            .where(
                LineItemClassification.tenant_id == tenant_id,
                LineItemClassification.normalized_line_item == norm_name,
                LineItemClassification.account_code == None,
            )
            .limit(1)
        )
        if not existing.scalar_one_or_none():
            db.add(
                LineItemClassification(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    original_line_item=norm_name,
                    normalized_line_item=norm_name,
                    source_format="broker",
                    account_code=None,
                    assigned_category=category,
                    confidence=0.95,
                    classification_source="seed",
                    created_at=now,
                )
            )
            added += 1
    await db.commit()
    return {"ok": True, "added": added}


@router.get("/stats", response_model=KnowledgeBaseStatsOut)
async def get_knowledge_base_stats(
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)
):
    tenant_id = get_tenant_id(current_user)
    total_result = await db.execute(
        select(func.count()).where(LineItemClassification.tenant_id == tenant_id)
    )
    total = total_result.scalar() or 0
    high_conf_result = await db.execute(
        select(func.count()).where(
            LineItemClassification.tenant_id == tenant_id, LineItemClassification.confidence >= 0.9
        )
    )
    high_conf = high_conf_result.scalar() or 0
    thirty_days_ago = datetime.now(timezone.utc) - timedelta(days=30)
    corrected_result = await db.execute(
        select(func.count()).where(
            LineItemClassification.tenant_id == tenant_id,
            LineItemClassification.classification_source == "human",
            LineItemClassification.confirmed_at >= thirty_days_ago,
        )
    )
    corrected_last_30d = corrected_result.scalar() or 0
    auto_classifiable_pct = high_conf / total * 100.0 if total > 0 else 0.0
    return KnowledgeBaseStatsOut(
        total=total,
        auto_classifiable_pct=round(auto_classifiable_pct, 1),
        corrected_last_30d=corrected_last_30d,
    )


@router.delete("/{classification_id}")
async def delete_classification(
    classification_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tenant_id = get_tenant_id(current_user)
    obj = await db.get(LineItemClassification, classification_id)
    if not obj or obj.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Classification not found")
    await db.delete(obj)
    await db.commit()
    return {"ok": True, "deleted_id": str(classification_id)}
