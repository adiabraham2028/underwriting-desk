import uuid
import json
import logging
from datetime import datetime, timezone
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from config import settings as app_settings
from models.classification import (
    LineItemClassification,
    ClassificationSession,
    ClassificationSessionItem,
)
from models.tenant_settings import TenantSettings
from services.llm_service import llm
from services.seed_classifications import (
    THE_21_CATEGORIES,
    GL_CODE,
    classify_by_gl,
    classify_by_name,
    normalize,
    gate_account_code,
)

logger = logging.getLogger(__name__)
SYSTEM_PROMPT = "You are a multifamily real estate analyst expert in chart of accounts classification. Classify financial statement line items into standardized categories. Return only valid JSON, no markdown."
CLAUDE_CHUNK_SIZE = 20


async def get_auto_accept_threshold(tenant_id: uuid.UUID, session: AsyncSession) -> float:
    result = await session.execute(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )
    settings = result.scalar_one_or_none()
    return settings.auto_accept_threshold if settings else 0.9


async def lookup_by_account_code(tenant_id: uuid.UUID, account_code: str, session: AsyncSession):
    result = await session.execute(
        select(LineItemClassification)
        .where(
            LineItemClassification.tenant_id == tenant_id,
            LineItemClassification.account_code == account_code,
        )
        .order_by(LineItemClassification.confidence.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def lookup_by_name(tenant_id: uuid.UUID, normalized_name: str, session: AsyncSession):
    result = await session.execute(
        select(LineItemClassification)
        .where(
            LineItemClassification.tenant_id == tenant_id,
            LineItemClassification.normalized_line_item == normalized_name,
            LineItemClassification.confidence >= 0.9,
        )
        .order_by(LineItemClassification.confidence.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def get_confirmed_examples(
    tenant_id: uuid.UUID, session: AsyncSession, limit: int = 30
) -> list:
    result = await session.execute(
        select(LineItemClassification)
        .where(
            LineItemClassification.tenant_id == tenant_id, LineItemClassification.confidence >= 0.9
        )
        .order_by(LineItemClassification.confidence.desc())
        .limit(limit)
    )
    return result.scalars().all()


def _build_claude_prompt(chunk: list[dict], examples_json: str, source_format: str) -> str:
    items_json = json.dumps(
        [
            {
                "line_item_name": item["name"],
                "account_code": item.get("account_code"),
                "trailing_total": item.get("trailing_total", 0),
            }
            for item in chunk
        ],
        indent=2,
    )
    categories_str = ", ".join(THE_21_CATEGORIES)
    return f'Classify these T12 line items into the standard categories.\n\nSTANDARD CATEGORIES (use exactly these strings):\n{categories_str}\n\nCONFIRMED EXAMPLES FROM THIS CLIENT:\n{examples_json}\n\nSOURCE FORMAT: {source_format}\n(desk_gl = has account codes in the input file; desk_ext = narrative categories; broker = generic)\n\nLINE ITEMS TO CLASSIFY:\n{items_json}\n\nReturn JSON:\n{{\n  "classifications": [\n    {{\n      "line_item_name": "original name",\n      "account_code": "code or null",\n      "category": "one of the 21 categories",\n      "confidence": 0.0-1.0,\n      "reasoning": "one sentence"\n    }}\n  ]\n}}\n\nRules:\n- TOTAL/SUBTOTAL/NET rows: set confidence 0.0, category "SKIP"\n- Employee apartment INCOME -> Payroll\n- Trash billed to tenants -> RUBSInc; trash expense -> Utilities\n- Turnover/MakeReady painting, carpet, cleaning -> Turnover\n- R&M NOT related to turnover -> Repairs\n- Cap Exp-* -> CapEx\n- Management fees -> MgmtFee (not Admin)\n- Loss to lease (can be positive or negative) -> LTL\n- Write-offs / delinquent rent -> BadDebt\n- Late fees -> OtherInc'


async def _classify_chunk_with_claude(
    chunk: list[dict], examples_json: str, source_format: str
) -> list[dict]:
    user_content = _build_claude_prompt(chunk, examples_json, source_format)
    try:
        result = await llm.complete_json_with_retry(SYSTEM_PROMPT, user_content, max_tokens=2048)
        classifications = result.get("classifications", [])
        lookup = {c["line_item_name"]: c for c in classifications}
        missing = [item["name"] for item in chunk if item["name"] not in lookup]
        if missing:
            raise ValueError(
                f"Claude answered {len(lookup)} of {len(chunk)} items in this chunk; missing (first 3): {missing[:3]}"
            )
        out = []
        for item in chunk:
            cl = lookup[item["name"]]
            confidence = float(cl.get("confidence", 0.5))
            out.append(
                {
                    **item,
                    "category": cl.get("category", "MiscExp"),
                    "confidence": confidence,
                    "reasoning": cl.get("reasoning", ""),
                    "match_type": "ai_high" if confidence >= 0.9 else "ai_low",
                }
            )
        return out
    except Exception as e:
        logger.error(f"Claude classification failed for a chunk of {len(chunk)} items: {e}")
        return [
            {
                **item,
                "category": "MiscExp",
                "confidence": 0.3,
                "match_type": "ai_low",
                "_llm_error_fallback": True,
            }
            for item in chunk
        ]


async def classify_with_claude(items: list[dict], examples: list, source_format: str) -> list[dict]:
    if not items:
        return []
    examples_json = json.dumps(
        [
            {
                "line_item": e.original_line_item,
                "account_code": e.account_code,
                "category": e.assigned_category,
            }
            for e in examples
        ],
        indent=2,
    )
    chunks = [items[i : i + CLAUDE_CHUNK_SIZE] for i in range(0, len(items), CLAUDE_CHUNK_SIZE)]
    logger.info(
        f"Classifying {len(items)} items with Claude in {len(chunks)} chunk(s) of up to {CLAUDE_CHUNK_SIZE} items each"
    )
    out: list[dict] = []
    for chunk in chunks:
        out.extend(await _classify_chunk_with_claude(chunk, examples_json, source_format))
    return out


async def classify_line_items(
    tenant_id: uuid.UUID,
    line_items: list[dict],
    source_format: str,
    session: AsyncSession,
    *,
    deal_id: uuid.UUID | None = None,
    profile=None,
) -> list[dict]:
    if app_settings.LLM_PROVIDER == "local":
        from services.local_classification import classify_local

        return await classify_local(
            tenant_id, line_items, session, llm, deal_id=deal_id, profile=profile
        )
    results: list[dict] = []
    needs_claude: list[dict] = []
    for item in line_items:
        code = str(item.get("account_code") or "").strip()
        name = item.get("name", "")
        if GL_CODE.match(code):
            cat = classify_by_gl(code)
            if cat == "SKIP":
                continue
            if cat is not None:
                results.append(
                    {**item, "category": cat, "confidence": 1.0, "match_type": "exact_known"}
                )
                continue
        cat = classify_by_name(name)
        if cat is not None:
            if cat == "SKIP":
                continue
            results.append(
                {**item, "category": cat, "confidence": 0.95, "match_type": "exact_known"}
            )
            continue
        norm = normalize(name)
        learned = await lookup_by_name(tenant_id, norm, session)
        if learned:
            results.append(
                {
                    **item,
                    "category": learned.assigned_category,
                    "confidence": learned.confidence,
                    "match_type": "exact_known",
                }
            )
            continue
        if code:
            learned_gl = await lookup_by_account_code(tenant_id, code, session)
            if learned_gl:
                cat = learned_gl.assigned_category
                if cat == "SKIP":
                    continue
                results.append(
                    {**item, "category": cat, "confidence": 1.0, "match_type": "exact_known"}
                )
                continue
        needs_claude.append(item)
    if needs_claude:
        logger.info(f"Sending {len(needs_claude)} unknown items to Claude (batched)")
        examples = await get_confirmed_examples(tenant_id, session)
        claude_results = await classify_with_claude(needs_claude, examples, source_format)
        results.extend(claude_results)
    else:
        logger.info("All items classified from seed data — 0 Claude calls")
    return sorted(results, key=lambda x: x.get("original_order", 0))


async def create_classification_session(
    deal_id: uuid.UUID,
    document_id: uuid.UUID | None,
    tenant_id: uuid.UUID,
    classified_items: list[dict],
    threshold: float,
    session: AsyncSession,
) -> tuple[ClassificationSession, list[ClassificationSessionItem]]:
    classified_items = [i for i in classified_items if i.get("category") != "SKIP"]
    auto_accepted = sum(
        (
            1
            for i in classified_items
            if i.get("match_type") == "exact_known"
            or (
                i.get("match_type") == "ai_high"
                if app_settings.LLM_PROVIDER == "local"
                else i["confidence"] >= threshold
            )
        )
    )
    needs_review = len(classified_items) - auto_accepted
    cs = ClassificationSession(
        id=uuid.uuid4(),
        deal_id=deal_id,
        document_id=document_id,
        tenant_id=tenant_id,
        status="pending_review" if needs_review > 0 else "approved",
        total_line_items=len(classified_items),
        auto_accepted=auto_accepted,
        needs_review=needs_review,
        created_at=datetime.now(timezone.utc),
    )
    session.add(cs)
    await session.flush()
    created_items: list[ClassificationSessionItem] = []
    for i, item in enumerate(classified_items):
        match_type = item.get("match_type", "ai_low")
        valid_match_types = {"exact_known", "ai_high", "ai_low", "human_override"}
        if match_type not in valid_match_types:
            match_type = "ai_low"
        session_item = ClassificationSessionItem(
            id=uuid.uuid4(),
            session_id=cs.id,
            line_item_name=item["name"],
            account_code=item.get("account_code"),
            monthly_values=item.get("monthly_values", {}),
            trailing_total=item.get("trailing_total", 0.0),
            ai_suggested_category=item["category"],
            ai_confidence=item["confidence"],
            final_category=item["category"],
            match_type=match_type,
            was_corrected=False,
            display_order=i,
        )
        session.add(session_item)
        created_items.append(session_item)
    await session.flush()
    return (cs, created_items)


async def apply_session_to_knowledge_base(
    session_obj: ClassificationSession,
    tenant_id: uuid.UUID,
    approved_by: uuid.UUID,
    db: AsyncSession,
) -> None:
    if app_settings.LLM_PROVIDER == "local":
        return
    result = await db.execute(
        select(ClassificationSessionItem).where(
            ClassificationSessionItem.session_id == session_obj.id,
            ClassificationSessionItem.was_corrected == True,
        )
    )
    corrected_items = result.scalars().all()
    now = datetime.now(timezone.utc)
    for item in corrected_items:
        if not item.final_category:
            continue
        normalized = normalize(item.line_item_name)
        existing = await db.execute(
            select(LineItemClassification)
            .where(
                LineItemClassification.tenant_id == tenant_id,
                LineItemClassification.normalized_line_item == normalized,
            )
            .limit(1)
        )
        existing_row = existing.scalar_one_or_none()
        if existing_row:
            existing_row.assigned_category = item.final_category
            existing_row.confidence = 1.0
            existing_row.classification_source = "human"
            existing_row.confirmed_by = approved_by
            existing_row.confirmed_at = now
            existing_row.override_reason = "Human correction via review UI"
        else:
            db.add(
                LineItemClassification(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    original_line_item=item.line_item_name,
                    normalized_line_item=normalized,
                    source_format="broker",
                    account_code=gate_account_code(item.account_code),
                    assigned_category=item.final_category,
                    confidence=1.0,
                    classification_source="human",
                    confirmed_by=approved_by,
                    confirmed_at=now,
                    deal_id=session_obj.deal_id,
                    created_at=now,
                )
            )
