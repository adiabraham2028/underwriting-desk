import uuid
import re
from urllib.parse import quote
from lxml.etree import XMLSyntaxError
import io
import zipfile
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from openpyxl import Workbook
from openpyxl.styles import Alignment
from database import get_db
from models.template import Template
from models.extraction import Extraction
from models.classification import ClassificationSession, ClassificationSessionItem
from routers.auth import get_current_user
from routers.deps import get_owned_deal
from models.user import User
from services.excel_exporter import (
    export_populated_model,
    charges_for_export,
    literal_cell,
    statement_months,
)
from routers.models import (
    _BOLD,
    _BOLD_CAT,
    _BOLD_LG,
    _GRAY_FILL,
    _BLUE_FILL,
    _CAT_FILL,
    _NUM_FMT,
    _CCY_FMT,
    _CATEGORY_LABELS,
    _set_col_widths,
    get_model,
    save_model,
    diff_snapshots,
)

router = APIRouter(tags=["models"])
router.get("/deals/{deal_id}/model")(get_model)
router.put("/deals/{deal_id}/model")(save_model)
router.get("/deals/{deal_id}/model/diff")(diff_snapshots)


def _download(deal_name, suffix):
    label = re.sub('[\\x00-\\x1f\\x7f<>:"/\\\\|?*]', "_", deal_name).strip(" .") or "Deal"
    label = label.encode("utf-8")[:170].decode("utf-8", "ignore").replace(" ", "_")
    if re.fullmatch("(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])", label):
        label = "Deal_" + label
    fallback = re.sub("[^A-Za-z0-9_.-]", "_", label)
    return {
        "Content-Disposition": f"""attachment; filename="{fallback}{suffix}"; filename*=UTF-8''{quote(label + suffix, safe='')}"""
    }


@router.get("/deals/{deal_id}/model/export")
async def export_model(
    deal_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    deal = await get_owned_deal(deal_id, current_user, db)
    if not deal.active_template_id:
        raise HTTPException(
            status_code=400,
            detail="No template assigned to this deal. Please assign a template before exporting.",
        )
    template = await db.get(Template, deal.active_template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    template_bytes = template.file_data
    sess_result = await db.execute(
        select(ClassificationSession)
        .where(ClassificationSession.deal_id == deal_id)
        .order_by(ClassificationSession.created_at.desc())
        .limit(1)
    )
    cls_session = sess_result.scalar_one_or_none()
    if not cls_session:
        raise HTTPException(
            status_code=400, detail="No classification data found. Upload and process a T12 first."
        )
    items_result = await db.execute(
        select(ClassificationSessionItem)
        .where(ClassificationSessionItem.session_id == cls_session.id)
        .order_by(ClassificationSessionItem.display_order)
    )
    session_items = items_result.scalars().all()
    rr_result = await db.execute(
        select(Extraction)
        .where(Extraction.deal_id == deal_id, Extraction.document_type == "rent_roll")
        .order_by(Extraction.created_at.desc())
        .limit(1)
    )
    rr_ext = rr_result.scalar_one_or_none()
    rr_data = rr_ext.extracted_data if rr_ext else {}
    om_result = await db.execute(
        select(Extraction)
        .where(Extraction.deal_id == deal_id, Extraction.document_type == "om")
        .order_by(Extraction.created_at.desc())
        .limit(1)
    )
    om_ext = om_result.scalar_one_or_none()
    om_data = om_ext.extracted_data if om_ext else {}
    t12_result = await db.execute(
        select(Extraction)
        .where(Extraction.deal_id == deal_id, Extraction.document_type == "t12")
        .order_by(Extraction.created_at.desc())
        .limit(1)
    )
    t12_ext = t12_result.scalar_one_or_none()
    period_start = t12_ext.extracted_data.get("period_start") if t12_ext else None
    if t12_ext and t12_ext.document_id != cls_session.document_id:
        raise HTTPException(
            409, "The latest T12 is missing its classifications. Reprocess before exporting."
        )
    if not session_items or any((not i.final_category for i in session_items)):
        raise HTTPException(422, "Assign a category to every T12 item before exporting the model.")
    location = ", ".join(filter(None, (deal.address, deal.city, deal.state, deal.zip_code)))
    om_data = {**om_data, "property_name": deal.name, "address": location or om_data.get("address")}
    try:
        export_bytes = export_populated_model(
            template_bytes=template_bytes,
            session_items=session_items,
            rent_roll_data=rr_data,
            om_data=om_data,
            unit_type_mapping=deal.unit_type_mapping,
            desc1_mapping=deal.desc1_mapping,
            period_start=period_start,
        )
        with zipfile.ZipFile(io.BytesIO(export_bytes)) as zf:
            is_xlsm = b"macroEnabled.main+xml" in zf.read("[Content_Types].xml")
    except (XMLSyntaxError, zipfile.BadZipFile, KeyError, IndexError, TypeError, AttributeError):
        raise HTTPException(
            422, "Invalid Excel template. Use the starter workbook or a compatible .xlsx or .xlsm."
        )
    except ValueError as error:
        raise HTTPException(422, str(error))
    ext = ".xlsm" if is_xlsm else ".xlsx"
    mime = (
        "application/vnd.ms-excel.sheet.macroEnabled.12"
        if is_xlsm
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return Response(content=export_bytes, media_type=mime, headers=_download(deal.name, ext))


@router.get("/deals/{deal_id}/export/t12")
async def export_t12(
    deal_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    deal = await get_owned_deal(deal_id, current_user, db)
    t12_result = await db.execute(
        select(Extraction)
        .where(Extraction.deal_id == deal_id, Extraction.document_type == "t12")
        .order_by(Extraction.created_at.desc())
        .limit(1)
    )
    t12_ext = t12_result.scalar_one_or_none()
    period_start = t12_ext.extracted_data.get("period_start") if t12_ext else None
    sess_result = await db.execute(
        select(ClassificationSession)
        .where(ClassificationSession.deal_id == deal_id)
        .order_by(ClassificationSession.created_at.desc())
        .limit(1)
    )
    cls_session = sess_result.scalar_one_or_none()
    if not cls_session:
        raise HTTPException(
            status_code=400, detail="No classification data found. Upload and process a T12 first."
        )
    items_result = await db.execute(
        select(ClassificationSessionItem)
        .where(ClassificationSessionItem.session_id == cls_session.id)
        .order_by(ClassificationSessionItem.display_order)
    )
    session_items = items_result.scalars().all()
    if t12_ext and getattr(t12_ext, "document_id", None) != getattr(
        cls_session, "document_id", None
    ):
        raise HTTPException(409, "Reprocess the latest T12 before exporting its classifications.")
    month_pairs = [
        (abbr, label) for abbr, label, _ in statement_months(period_start, session_items)
    ]
    wb = Workbook()
    ws = wb.active
    ws.title = "T12 Income Statement"
    literal_cell(ws, 1, 1, deal.name).font = _BOLD_LG
    ws.cell(2, 1, "Income Statement (12 months)").font = _BOLD
    if month_pairs:
        period_str = f"Period: {month_pairs[0][1]} – {month_pairs[-1][1]}"
        ws.cell(3, 1, period_str)
    ws.cell(5, 1, "Line Item").font = _BOLD
    ws.cell(5, 1).fill = _BLUE_FILL
    for col_idx, (_, label) in enumerate(month_pairs, start=2):
        c = ws.cell(5, col_idx, label)
        c.font = _BOLD
        c.fill = _BLUE_FILL
        c.alignment = Alignment(horizontal="right")
    ws.cell(5, 14, "Total").font = _BOLD
    ws.cell(5, 14).fill = _BLUE_FILL
    ws.cell(5, 14).alignment = Alignment(horizontal="right")
    ws.cell(5, 15, "Classification").font = _BOLD
    ws.cell(5, 15).fill = _BLUE_FILL
    from collections import OrderedDict

    groups: OrderedDict[str, list] = OrderedDict()
    for item in session_items:
        cat = item.final_category or "Uncategorized"
        groups.setdefault(cat, []).append(item)
    data_row = 6
    shade = False
    for cat, cat_items in groups.items():
        label = _CATEGORY_LABELS.get(cat, cat.upper())
        ws.merge_cells(start_row=data_row, start_column=1, end_row=data_row, end_column=15)
        c = literal_cell(ws, data_row, 1, label)
        c.font = _BOLD_CAT
        c.fill = _CAT_FILL
        data_row += 1
        for item in cat_items:
            mv = item.monthly_values or {}
            row_fill = _GRAY_FILL if shade else None
            literal_cell(ws, data_row, 1, item.line_item_name)
            if row_fill:
                ws.cell(data_row, 1).fill = row_fill
            for col_idx, (abbr, _) in enumerate(month_pairs, start=2):
                val = mv.get(abbr) or 0
                c = ws.cell(data_row, col_idx, val)
                c.number_format = _NUM_FMT
                c.alignment = Alignment(horizontal="right")
                if row_fill:
                    c.fill = row_fill
            total_cell = ws.cell(data_row, 14, item.trailing_total or 0)
            total_cell.number_format = _NUM_FMT
            total_cell.alignment = Alignment(horizontal="right")
            if row_fill:
                total_cell.fill = row_fill
            cls_cell = literal_cell(ws, data_row, 15, label)
            if row_fill:
                cls_cell.fill = row_fill
            shade = not shade
            data_row += 1
        data_row += 1
    _set_col_widths(ws, [36] + [11] * 12 + [13, 24])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=_download(deal.name, "_T12.xlsx"),
    )


@router.get("/deals/{deal_id}/export/rentroll")
async def export_rentroll(
    deal_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    deal = await get_owned_deal(deal_id, current_user, db)
    rr_result = await db.execute(
        select(Extraction)
        .where(Extraction.deal_id == deal_id, Extraction.document_type == "rent_roll")
        .order_by(Extraction.created_at.desc())
        .limit(1)
    )
    rr_ext = rr_result.scalar_one_or_none()
    if not rr_ext:
        raise HTTPException(
            status_code=400, detail="No rent roll data found. Upload a rent roll document first."
        )
    rr_data = rr_ext.extracted_data or {}
    as_of_date = rr_data.get("as_of_date") or ""
    unit_mix = rr_data.get("unit_mix") or []
    wb = Workbook()
    ws = wb.active
    ws.title = "Rent Roll"
    literal_cell(ws, 1, 1, deal.name).font = _BOLD_LG
    ws.cell(2, 1, "Rent Roll with Lease Charges").font = _BOLD
    ws.cell(3, 1, f"As Of: {as_of_date}")
    HEADERS = [
        "Unit",
        "Unit Type",
        "SF",
        "Status",
        "Market Rent",
        "Charge Code",
        "Amount",
        "Move In",
        "Lease Expiration",
    ]
    for col_idx, h in enumerate(HEADERS, start=1):
        c = ws.cell(5, col_idx, h)
        c.font = _BOLD
        c.fill = _BLUE_FILL
    data_row = 6
    shade = False
    for unit in unit_mix:
        unit_number = unit.get("unit_number") or ""
        unit_type = unit.get("unit_type") or ""
        sf = unit.get("sf")
        status = unit.get("status") or ""
        market_rent = unit.get("market_rent")
        move_in = unit.get("move_in") or ""
        lease_exp = unit.get("lease_expiration") or ""
        row_fill = _GRAY_FILL if shade else None
        for charge_code, amount in charges_for_export(unit):
            row_vals = [
                unit_number,
                unit_type,
                sf,
                status.upper(),
                market_rent,
                charge_code,
                amount,
                move_in,
                lease_exp,
            ]
            for col_idx, val in enumerate(row_vals, start=1):
                c = literal_cell(ws, data_row, col_idx, val)
                if col_idx in (5, 7) and val is not None:
                    c.number_format = _CCY_FMT
                if row_fill:
                    c.fill = row_fill
            data_row += 1
        shade = not shade
    _set_col_widths(ws, [8, 12, 7, 10, 14, 14, 12, 12, 18])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=_download(deal.name, "_RentRoll.xlsx"),
    )


@router.get("/deals/{deal_id}/extractions/om")
async def get_om_extraction(
    deal_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    deal = await get_owned_deal(deal_id, current_user, db)
    result = await db.execute(
        select(Extraction)
        .where(Extraction.deal_id == deal_id, Extraction.document_type == "om")
        .order_by(Extraction.created_at.desc())
        .limit(1)
    )
    extraction = result.scalar_one_or_none()
    if not extraction:
        raise HTTPException(status_code=404, detail="No offering memorandum extraction found")
    return extraction.extracted_data
