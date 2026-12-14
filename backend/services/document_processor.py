import uuid
import asyncio
from config import settings
import logging
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from database import async_session_maker
from models.document import Document
from models.extraction import Extraction
from models.snapshot import ModelSnapshot
from models.deal import Deal
from models.template import Template
from models.expense_comp import ExpenseComp
from services.pdf_extractor import detect_format, extract_pdf_text
from services.excel_extractor import extract_excel_text_with_row_map
from services.docx_extractor import extract_docx_text
from services.extraction_service import extract, detect_conflicts
from services.model_populator import (
    build_luckysheet_json,
    build_t12_extraction_from_session,
    repopulate_model,
    DEFAULT_CELL_MAPPING,
)
from services.flag_service import create_flags_from_extraction
from services.format_detector import detect_t12_format
from services.t12_extractor import (
    extract_t12_line_items_with_rejects,
    render_reject_summary,
    render_degraded_classification_summary,
    render_unresolved_subtotal_summary,
)
from services.classification_service import (
    classify_line_items,
    create_classification_session,
    get_auto_accept_threshold,
)
from services.seed_classifications import THE_21_CATEGORIES

logger = logging.getLogger(__name__)
MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _build_rent_roll_extraction(parsed_units: list[dict]) -> dict:
    total = len(parsed_units)
    occupied = sum((1 for u in parsed_units if u.get("status") == "occupied"))
    occ_rents = [
        u.get("base_rent", 0)
        for u in parsed_units
        if u.get("base_rent") and u.get("status") == "occupied"
    ]
    mkt_rents = [u.get("market_rent", 0) for u in parsed_units if u.get("market_rent")]
    avg_current = round(sum(occ_rents) / len(occ_rents), 2) if occ_rents else 0
    avg_market = round(sum(mkt_rents) / len(mkt_rents), 2) if mkt_rents else 0
    return {
        "property_name": None,
        "total_units": total,
        "occupied_units": occupied,
        "occupancy_rate": round(occupied / total, 4) if total else 0,
        "avg_current_rent": avg_current,
        "avg_market_rent": avg_market,
        "total_current_monthly_income": round(
            sum((u.get("base_rent", 0) for u in parsed_units)), 2
        ),
        "total_market_monthly_income": round(
            sum((u.get("market_rent", 0) or 0 for u in parsed_units)), 2
        ),
        "loss_to_lease": round(
            sum(((u.get("market_rent", 0) or 0) - u.get("base_rent", 0) for u in parsed_units)), 2
        ),
        "unit_mix": parsed_units,
        "ancillary_income": {},
        "flags": [],
        "confidence_scores": {
            "total_units": 0.99,
            "occupancy_rate": 0.99,
            "unit_mix_completeness": 0.95,
            "rent_data": 0.95,
        },
    }


def _build_t12_salvage_extraction(items: list[dict]) -> dict:
    trailing_totals: dict[str, float] = {}
    monthly_by_cat: dict[str, dict] = {}
    line_items_out = []
    month_labels: list[str] = []
    for item in items:
        cat = item.get("category")
        mv = item.get("monthly_values") or {}
        total = float(item.get("trailing_total") or 0)
        if cat and cat != "SKIP":
            bucket = monthly_by_cat.setdefault(cat, {})
            trailing_totals[cat] = trailing_totals.get(cat, 0.0) + total
            for m, v in mv.items():
                bucket[m] = bucket.get(m, 0.0) + float(v or 0)
        if not month_labels and mv:
            month_labels = list(mv.keys())
        line_items_out.append(
            {
                "name": item.get("name"),
                "account_code": item.get("account_code"),
                "category": cat,
                "monthly_values": mv,
                "trailing_total": total,
            }
        )
    months = []
    for label in month_labels:
        month_dict: dict = {"month": label}
        for cat, mv in monthly_by_cat.items():
            month_dict[cat] = mv.get(label, 0)
        months.append(month_dict)
    return {
        "trailing_totals": trailing_totals,
        "monthly_by_category": monthly_by_cat,
        "months": months,
        "line_items": line_items_out,
        "month_labels": month_labels,
        "classified_items_count": len(line_items_out),
        "confidence_scores": {},
    }


async def _salvage_t12_extraction_and_commit(
    session: AsyncSession,
    document_id: uuid.UUID,
    deal_id: uuid.UUID,
    user_id: uuid.UUID,
    extracted_result: dict,
    model_used: str,
    warning_text: str | None,
) -> None:
    await session.rollback()
    doc = await session.get(Document, document_id)
    if not doc:
        logger.error(f"T12 salvage: document {document_id} not found after rollback")
        return
    confidence_scores = extracted_result.get("confidence_scores", {})
    session.add(
        Extraction(
            id=uuid.uuid4(),
            document_id=document_id,
            deal_id=deal_id,
            document_type="t12",
            extracted_data=extracted_result,
            confidence_scores=confidence_scores,
            claude_model_used=model_used,
            created_at=datetime.now(timezone.utc),
        )
    )
    doc.extraction_status = "complete"
    if warning_text:
        doc.extraction_warning = warning_text
    deal = await session.get(Deal, deal_id)
    if deal:
        deal.last_updated = datetime.now(timezone.utc)
    await session.commit()
    logger.info(
        f"Document {document_id}: T12 salvaged after a non-extraction failure; committed a standalone Extraction with {len(extracted_result.get('line_items', []))} line items."
    )


def _build_t12_extraction(classified_items: list[dict]) -> dict:
    by_category: dict[str, float] = {}
    monthly_by_cat: dict[str, dict] = {}
    for item in classified_items:
        cat = item.get("category")
        if not cat or cat == "SKIP":
            continue
        total = float(item.get("trailing_total") or 0)
        by_category[cat] = by_category.get(cat, 0) + total
        mv = item.get("monthly_values") or {}
        if cat not in monthly_by_cat:
            monthly_by_cat[cat] = {m: 0.0 for m in MONTH_LABELS}
        for m in MONTH_LABELS:
            monthly_by_cat[cat][m] = monthly_by_cat[cat].get(m, 0.0) + float(mv.get(m, 0) or 0)
    return {
        "trailing_totals": by_category,
        "monthly_by_category": monthly_by_cat,
        "classified_items_count": len(classified_items),
        "confidence_scores": {"classification": 0.95},
    }


async def _build_deal_expense_comp(
    deal: Deal,
    classified_items: list[dict],
    session: AsyncSession,
    uploaded_by: uuid.UUID,
    tenant_id: uuid.UUID,
) -> ExpenseComp | None:
    try:
        metrics: dict[str, float] = {}
        for item in classified_items:
            cat = item.get("category")
            if cat and cat != "SKIP" and (cat in THE_21_CATEGORIES):
                metrics[cat] = metrics.get(cat, 0.0) + float(item.get("trailing_total") or 0)
        if not metrics:
            return None
        num_units = deal.total_units
        per_unit_yr = {k: round(v / num_units, 2) for k, v in metrics.items()} if num_units else {}
        per_unit_mo = {k: round(v / 12, 2) for k, v in per_unit_yr.items()}
        existing = await session.execute(
            select(ExpenseComp).where(ExpenseComp.deal_id == deal.id, ExpenseComp.source == "deal")
        )
        for old in existing.scalars().all():
            await session.delete(old)
        new_comp = ExpenseComp(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            property_name=deal.name,
            city=deal.city,
            state=deal.state,
            num_units=num_units,
            financial_stmt_year=str(datetime.now(timezone.utc).year - 1),
            financial_stmt_type="T12",
            metrics=metrics,
            metrics_per_unit_yr=per_unit_yr,
            metrics_per_unit_mo=per_unit_mo,
            source="deal",
            deal_id=deal.id,
            created_at=datetime.now(timezone.utc),
            uploaded_by=uploaded_by,
        )
        session.add(new_comp)
        logger.info(f"Expense comp updated for deal {deal.id}")
        return new_comp
    except Exception as e:
        logger.warning(f"Expense comp build failed for deal {deal.id}: {e}")
        return None


_desktop_queue = asyncio.Lock()


async def process_document(document_id: uuid.UUID, deal_id: uuid.UUID, user_id: uuid.UUID):
    if settings.LLM_PROVIDER == "local":
        from services.processing_progress import current_document, describe, progress

        async with _desktop_queue:
            token = current_document.set(document_id)
            try:
                describe("Reading the source document")
                return await _process(document_id, deal_id, user_id)
            finally:
                current_document.reset(token)
                progress.pop(document_id, None)
    return await _process(document_id, deal_id, user_id)


async def _process(document_id: uuid.UUID, deal_id: uuid.UUID, user_id: uuid.UUID):
    async with async_session_maker() as session:
        try:
            doc = await session.get(Document, document_id)
            if not doc:
                logger.error(f"Document {document_id} not found")
                return
            doc.extraction_status = "processing"
            await session.commit()
            file_format = detect_format(doc.file_data, doc.file_name)
            doc.file_format = file_format
            local = settings.LLM_PROVIDER == "local"
            if local:
                await session.commit()
            else:
                await session.flush()
            row_map: list[int | None] | None = None
            sheet = None
            if local and file_format == "excel" and (doc.document_type in ("t12", "rent_roll")):
                from services.local_sheet import prepare_local_sheet

                sheet = await asyncio.to_thread(
                    prepare_local_sheet, doc.file_data, doc.file_name, doc.document_type
                )
            if file_format in ("pdf_digital", "pdf_scanned"):
                if local:
                    text = await asyncio.to_thread(extract_pdf_text, doc.file_data, file_format)
                else:
                    text = extract_pdf_text(doc.file_data, file_format)
            elif file_format == "excel":
                if sheet:
                    text, row_map = await asyncio.to_thread(
                        extract_excel_text_with_row_map, sheet.data
                    )
                else:
                    text, row_map = extract_excel_text_with_row_map(doc.file_data)
            elif file_format == "docx":
                text = extract_docx_text(doc.file_data)
            else:
                text = ""
            extracted_result: dict = {}
            model_used = "local_parser"
            classification_session_obj = None
            if doc.document_type == "rent_roll":
                from services.rent_roll_parser import parse_rent_roll_any_format
                from services.desk_rent_roll_parser import parse_desk_rent_roll_excel
                from services.excel_exporter import (
                    get_template_unit_type_map,
                    map_desk_to_template_codes,
                    map_unit_types_with_claude,
                )
                from services.llm_service import llm as llm_svc

                if local and file_format.startswith("pdf"):
                    from services.local_documents import pdf_roll

                    extracted_result = await pdf_roll(text)
                    doc.extraction_warning = "PDF rent roll. Verify unit counts, occupancy and rents against the source before export."
                    model_used = "local_pdf"
                else:
                    extracted_result = await parse_rent_roll_any_format(
                        file_bytes=sheet.data if sheet else doc.file_data,
                        filename=sheet.filename if sheet else doc.file_name,
                        llm_service=llm_svc,
                        desk_parser_fn=parse_desk_rent_roll_excel,
                    )
                rentable_warning = extracted_result.get("rentable_units_warning")
                if rentable_warning:
                    doc.extraction_warning = rentable_warning
                unit_mix = extracted_result.get("unit_mix", [])
                if unit_mix:
                    try:
                        deal_for_mapping = await session.get(Deal, deal_id)
                        if deal_for_mapping and deal_for_mapping.active_template_id:
                            tmpl = await session.get(Template, deal_for_mapping.active_template_id)
                            if tmpl and tmpl.file_data:
                                tmpl_types = get_template_unit_type_map(tmpl.file_data)
                                mapping = map_desk_to_template_codes(unit_mix, tmpl_types)
                                unmapped = sum((1 for v in mapping.values() if v not in tmpl_types))
                                if not local and unmapped > len(mapping) * 0.3 and tmpl_types:
                                    unique_types = list(
                                        {
                                            u["unit_type"]: {
                                                "code": u["unit_type"],
                                                "sf": u.get("sf"),
                                                "beds": u.get("beds", 0),
                                                "baths": u.get("baths", 0),
                                                "count": sum(
                                                    (
                                                        1
                                                        for x in unit_mix
                                                        if x["unit_type"] == u["unit_type"]
                                                    )
                                                ),
                                            }
                                            for u in unit_mix
                                        }.values()
                                    )
                                    mapping = await map_unit_types_with_claude(
                                        unique_types, tmpl_types, llm_svc
                                    )
                                deal_for_mapping.unit_type_mapping = mapping
                                logger.info(f"Unit type mapping cached: {len(mapping)} types")
                    except Exception as map_exc:
                        distinct_types = sorted(
                            {u.get("unit_type") for u in unit_mix if u.get("unit_type")}
                        )
                        logger.warning(
                            f"Unit type mapping step failed and was skipped (extraction is unaffected): {map_exc}",
                            exc_info=True,
                        )
                        mapping_warning = f"Unit types could not be mapped to the model template (mapping step unavailable: {map_exc}). Affected unit types ({len(distinct_types)}): {', '.join(distinct_types)}. The Excel export will show raw unit-type codes for these units instead of template categories until a later upload succeeds."
                        doc.extraction_warning = (
                            f"{doc.extraction_warning}\n\n{mapping_warning}"
                            if doc.extraction_warning
                            else mapping_warning
                        )
                if extracted_result.get("total_units", 0) == 0:
                    from services.rent_roll_parser import _is_desk_excel

                    parser_cause = extracted_result.get("error")
                    if parser_cause:
                        cause = parser_cause
                    elif _is_desk_excel(sheet.data if sheet else doc.file_data):
                        cause = (
                            "a recognized rent roll layout was found but contained zero unit rows"
                        )
                    else:
                        cause = "no recognizable rent roll data region was found in this file"
                    raise ValueError(f"Rent roll extraction produced 0 units: {cause}")
                if local:
                    from services.local_desc1_memory import refresh_floor_plans

                    message = await refresh_floor_plans(
                        session, deal_id, extracted_result, sheet.layout if sheet else None
                    )
                    if message:
                        doc.extraction_warning = "\n\n".join(
                            filter(None, [doc.extraction_warning, message])
                        )
            elif doc.document_type == "t12":
                tenant_id = user_id
                source_format = detect_t12_format(text)
                logger.info(f"T12 source format: {source_format}")
                line_items, rejected_rows = extract_t12_line_items_with_rejects(
                    text, source_format, row_map=row_map
                )
                logger.info(f"T12 line items extracted: {len(line_items)}")
                if not line_items:
                    raise ValueError(
                        "T12 extraction produced 0 line items: no recognizable T12 data region was found in this file"
                    )
                t12_warning_parts: list[str] = []
                if sheet and sheet.warning:
                    t12_warning_parts.append(sheet.warning)
                if rejected_rows:
                    for r in rejected_rows:
                        logger.warning(
                            f"T12 row could not be parsed and was excluded (reason={r.get('parse_error')!r}): {r.get('raw_line')!r}"
                        )
                    t12_warning_parts.append(render_reject_summary(rejected_rows))
                unresolved_rows = [li for li in line_items if li.get("_unresolved_subtotal")]
                if unresolved_rows:
                    for u in unresolved_rows:
                        logger.warning(
                            f"T12 row could not be classified as detail or subtotal; kept in totals and surfaced ({u.get('_source_row_kind')} {u.get('_source_row')}): {u.get('name')!r} = {u.get('trailing_total')}"
                        )
                    t12_warning_parts.append(render_unresolved_subtotal_summary(unresolved_rows))
                for li in line_items:
                    li.pop("_unresolved_subtotal", None)
                    li.pop("_source_row", None)
                    li.pop("_source_row_kind", None)
                classified: list[dict] = []
                created_session_items: list = []
                try:
                    context = {}
                    if local:
                        from services.t12_profiles import statement_profile, attach_profile

                        profile = statement_profile(sheet.layout if sheet else None, line_items)
                        context = {"deal_id": deal_id, "profile": profile}
                    classified = await classify_line_items(
                        tenant_id=tenant_id,
                        line_items=line_items,
                        source_format=source_format,
                        session=session,
                        **context,
                    )
                    degraded = [i for i in classified if i.get("_llm_error_fallback")]
                    if degraded:
                        t12_warning_parts.append(
                            f"Local inference failed for {len(degraded)} rows. Review their provisional rule or MiscExp assignments before export. "
                            + ", ".join((i["name"] for i in degraded))
                            if local
                            else render_degraded_classification_summary(degraded)
                        )
                    threshold = await get_auto_accept_threshold(tenant_id, session)
                    classification_session_obj, created_session_items = (
                        await create_classification_session(
                            deal_id=deal_id,
                            document_id=document_id,
                            tenant_id=tenant_id,
                            classified_items=classified,
                            threshold=threshold,
                            session=session,
                        )
                    )
                    if local:
                        await attach_profile(session, classification_session_obj.id, profile)
                    logger.info(
                        f"Classification session {classification_session_obj.id}: status={classification_session_obj.status}, auto_accepted={classification_session_obj.auto_accepted}, needs_review={classification_session_obj.needs_review}"
                    )
                    session_items = sorted(created_session_items, key=lambda si: si.display_order)
                    month_labels: list[str] = []
                    for si in session_items:
                        mv = si.monthly_values or {}
                        if mv:
                            month_labels = list(mv.keys())
                            break
                    extracted_result = build_t12_extraction_from_session(
                        session_items, month_labels
                    )
                except Exception as classify_exc:
                    logger.error(
                        f"T12 classification/persistence step failed after a successful extraction of {len(line_items)} rows for document {document_id}; salvaging the extraction: {classify_exc}",
                        exc_info=True,
                    )
                    await session.rollback()
                    classification_session_obj = None
                    created_session_items = []
                    if classified:
                        extracted_result = _build_t12_salvage_extraction(classified)
                        source_desc = "classified line items (a later persistence step failed)"
                    else:
                        extracted_result = _build_t12_salvage_extraction(line_items)
                        source_desc = "raw extracted line items (classification did not complete)"
                    salvaged_count = len(extracted_result["line_items"])
                    salvaged_sum = round(
                        sum(
                            (
                                float(li.get("trailing_total") or 0)
                                for li in extracted_result["line_items"]
                            )
                        ),
                        2,
                    )
                    t12_warning_parts.append(
                        f"Classification/persistence step failed after extraction succeeded ({classify_exc}); this T12 was salvaged from {source_desc} — {salvaged_count} line items, annual sum {salvaged_sum:,.2f}. No review/classification session was created for this upload and the model spreadsheet was not rebuilt from it; re-upload after the underlying issue is resolved to get full classification review."
                    )
                    warning_text = "\n\n".join(t12_warning_parts)
                    await _salvage_t12_extraction_and_commit(
                        session,
                        document_id,
                        deal_id,
                        user_id,
                        extracted_result,
                        model_used,
                        warning_text,
                    )
                    return
                if file_format == "excel":
                    try:
                        import re as _re
                        import io as _io

                        if local:
                            header_rows = [line.split("|") for line in text.splitlines()[:6]]
                        else:
                            import pandas as _pd

                            df_head = _pd.read_excel(
                                _io.BytesIO(doc.file_data), header=None, nrows=5
                            )
                            header_rows = [row for _, row in df_head.iterrows()]
                        _month_map = {
                            "Jan": 1,
                            "Feb": 2,
                            "Mar": 3,
                            "Apr": 4,
                            "May": 5,
                            "Jun": 6,
                            "Jul": 7,
                            "Aug": 8,
                            "Sep": 9,
                            "Oct": 10,
                            "Nov": 11,
                            "Dec": 12,
                        }
                        for hrow in header_rows:
                            for cell in hrow:
                                if cell and "Period" in str(cell):
                                    m = _re.search("(\\w{3})\\s+(\\d{4})", str(cell))
                                    if m:
                                        mn = _month_map.get(m.group(1)[:3], 1)
                                        yr = int(m.group(2))
                                        extracted_result["period_start"] = f"{yr}-{mn:02d}-01"
                                        logger.info(
                                            f"T12 period start extracted: {extracted_result['period_start']}"
                                        )
                                    break
                    except Exception as _e:
                        logger.warning(f"Could not extract T12 period start: {_e}")
                    if not extracted_result.get("period_start"):
                        from services.t12_extractor import detect_period_start

                        fallback_start = detect_period_start(text)
                        if fallback_start:
                            extracted_result["period_start"] = fallback_start
                            logger.info(
                                f"T12 period start extracted from the month-header row (no 'Period =' string found): {fallback_start}"
                            )
                if local:
                    model_used = "local_t12"
                    if extracted_result.get("period_start"):
                        import calendar

                        start = datetime.fromisoformat(extracted_result["period_start"])
                        end_month = (start.month + 10) % 12 + 1
                        end_year = start.year + (1 if start.month > 1 else 0)
                        extracted_result["period_end"] = (
                            f"{end_year}-{end_month:02}-{calendar.monthrange(end_year, end_month)[1]}"
                        )
                if t12_warning_parts:
                    doc.extraction_warning = "\n\n".join(t12_warning_parts)
            else:
                extracted_result = await extract(doc.document_type, text)
                model_used = extracted_result.pop("_model_used", "claude-sonnet-4-6")
            if sheet and sheet.warning and (doc.document_type == "rent_roll"):
                doc.extraction_warning = "\n\n".join(
                    filter(None, [doc.extraction_warning, sheet.warning])
                )
            confidence_scores = extracted_result.get("confidence_scores", {})
            new_extraction = Extraction(
                id=uuid.uuid4(),
                document_id=document_id,
                deal_id=deal_id,
                document_type=doc.document_type,
                extracted_data=extracted_result,
                confidence_scores=confidence_scores,
                claude_model_used=model_used,
                created_at=datetime.now(timezone.utc),
            )
            session.add(new_extraction)
            await session.flush()
            deal = await session.get(Deal, deal_id)
            if doc.document_type == "t12" and classification_session_obj:
                try:
                    await repopulate_model(deal_id, session, user_id)
                except Exception as repop_exc:
                    logger.error(
                        f"repopulate_model failed after a successful T12 extraction for document {document_id}; salvaging: {repop_exc}",
                        exc_info=True,
                    )
                    existing_warning = doc.extraction_warning
                    parts = ([existing_warning] if existing_warning else []) + [
                        f"The model spreadsheet could not be rebuilt from this upload's classification ({repop_exc}); the extraction and its classification session were saved, but the deal's model snapshot was not refreshed. Re-upload or trigger a model rebuild to pick up these values."
                    ]
                    await _salvage_t12_extraction_and_commit(
                        session,
                        document_id,
                        deal_id,
                        user_id,
                        extracted_result,
                        model_used,
                        "\n\n".join(parts),
                    )
                    return
            else:
                extractions_result = await session.execute(
                    select(Extraction)
                    .where(Extraction.deal_id == deal_id)
                    .order_by(Extraction.created_at)
                )
                all_extractions = extractions_result.scalars().all()
                rr_data = t12_data = om_data = conflict_data = None
                for ext in all_extractions:
                    if ext.document_type == "rent_roll":
                        rr_data = ext.extracted_data
                    elif ext.document_type == "t12":
                        t12_data = ext.extracted_data
                    elif ext.document_type == "om":
                        om_data = ext.extracted_data
                if not local and rr_data and t12_data and om_data:
                    try:
                        conflict_data = await detect_conflicts(rr_data, t12_data, om_data)
                    except Exception as e:
                        logger.warning(f"Conflict detection failed: {e}")
                cell_mapping = DEFAULT_CELL_MAPPING
                if deal and deal.active_template_id:
                    tmpl = await session.get(Template, deal.active_template_id)
                    if tmpl and tmpl.cell_mapping:
                        cell_mapping = tmpl.cell_mapping
                luckysheet_json = build_luckysheet_json(rr_data, t12_data, om_data, cell_mapping)
                await session.execute(
                    update(ModelSnapshot)
                    .where(ModelSnapshot.deal_id == deal_id, ModelSnapshot.is_active == True)
                    .values(is_active=False)
                )
                session.add(
                    ModelSnapshot(
                        id=uuid.uuid4(),
                        deal_id=deal_id,
                        snapshot_name=f"Auto-generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')}",
                        luckysheet_json=luckysheet_json,
                        template_id=deal.active_template_id if deal else None,
                        created_at=datetime.now(timezone.utc),
                        created_by=user_id,
                        is_active=True,
                    )
                )
            await session.flush()
            _conflict_data = locals().get("conflict_data")
            if local:
                from models.flag import Flag
                from sqlalchemy import delete

                related = select(Document.id).where(
                    Document.deal_id == deal_id, Document.document_type == doc.document_type
                )
                await session.execute(
                    delete(Flag).where(
                        Flag.deal_id == deal_id,
                        Flag.resolved.is_(False),
                        Flag.document_id.in_(related) | (Flag.flag_type == "conflict"),
                    )
                )
                latest = {}
                for entry in await session.scalars(
                    select(Extraction)
                    .where(Extraction.deal_id == deal_id)
                    .order_by(Extraction.created_at.desc())
                ):
                    latest.setdefault(entry.document_type, entry.extracted_data)
                if "rent_roll" in latest and "om" in latest:
                    _conflict_data = await detect_conflicts(
                        latest["rent_roll"], latest.get("t12", {}), latest["om"]
                    )
            if doc.document_type == "t12":
                try:
                    await create_flags_from_extraction(
                        session,
                        deal_id,
                        document_id,
                        doc.document_type,
                        extracted_result,
                        _conflict_data,
                    )
                except Exception as flag_exc:
                    logger.error(
                        f"create_flags_from_extraction failed after a successful T12 extraction for document {document_id}; salvaging: {flag_exc}",
                        exc_info=True,
                    )
                    existing_warning = doc.extraction_warning
                    parts = ([existing_warning] if existing_warning else []) + [
                        f"Review flags could not be generated for this upload ({flag_exc}); the extraction and its classification session were saved regardless."
                    ]
                    await _salvage_t12_extraction_and_commit(
                        session,
                        document_id,
                        deal_id,
                        user_id,
                        extracted_result,
                        model_used,
                        "\n\n".join(parts),
                    )
                    return
            else:
                await create_flags_from_extraction(
                    session,
                    deal_id,
                    document_id,
                    doc.document_type,
                    extracted_result,
                    _conflict_data,
                )
            new_expense_comp = None
            if doc.document_type == "t12" and deal:
                try:
                    classified_for_comp = []
                    if classification_session_obj:
                        from models.classification import ClassificationSessionItem

                        items_res = await session.execute(
                            select(ClassificationSessionItem).where(
                                ClassificationSessionItem.session_id
                                == classification_session_obj.id
                            )
                        )
                        classified_for_comp = [
                            {"category": i.final_category, "trailing_total": i.trailing_total}
                            for i in items_res.scalars().all()
                        ]
                    new_expense_comp = await _build_deal_expense_comp(
                        deal=deal,
                        classified_items=classified_for_comp,
                        session=session,
                        uploaded_by=user_id,
                        tenant_id=user_id,
                    )
                except Exception as e:
                    logger.warning(f"Expense comp build failed: {e}")
            doc.extraction_status = "complete"
            if deal:
                deal.last_updated = datetime.now(timezone.utc)
            await session.commit()
            logger.info(f"Document {document_id} processed successfully")
        except Exception as e:
            logger.error(f"Error processing document {document_id}: {e}", exc_info=True)
            try:
                await session.rollback()
            except Exception as rollback_exc:
                logger.error(f"Failed to roll back outer session: {rollback_exc}")
            try:
                async with async_session_maker() as err_session:
                    err_doc = await err_session.get(Document, document_id)
                    if err_doc:
                        err_doc.extraction_status = "failed"
                        err_doc.extraction_error = str(e)[:500]
                        await err_session.commit()
            except Exception as inner_e:
                logger.error(f"Failed to update error status: {inner_e}")
