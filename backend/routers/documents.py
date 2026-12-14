import asyncio
import logging
from urllib.parse import quote
from config import settings
import uuid
from datetime import datetime, timezone
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    UploadFile,
    File,
    Form,
    BackgroundTasks,
    Response,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from database import get_db
from models.deal import Deal
from models.document import Document
from schemas.document import DocumentOut, DocumentStatusOut
from routers.auth import get_current_user, require_admin
from routers.deps import get_owned_deal
from models.user import User
from services.pdf_extractor import detect_format, is_pdf
from services.document_processor import process_document
from services.document_type_detector import detect_document_type

logger = logging.getLogger(__name__)
router = APIRouter(tags=["documents"])
VALID_DOC_TYPES = {"rent_roll", "t12", "om", "other"}
_SHAPE_CHECKED_TYPES = {"t12", "rent_roll"}
_MISMATCH_LABEL = {
    "t12": "a T12 (trailing 12-month financial statement)",
    "rent_roll": "a rent roll (unit roster)",
}
PDF_T12_REFUSAL_MESSAGE = "PDF T12 statements are not supported for automatic extraction. A PDF has no reliable cell structure to check totals against, so parsing one could silently produce wrong numbers with none of the safeguards the Excel path has. Please export this T12 to Excel (.xlsx) and upload that instead."


def _pdf_t12_refusal_reason(document_type: str, file_bytes: bytes) -> str | None:
    if document_type == "t12" and is_pdf(file_bytes):
        return PDF_T12_REFUSAL_MESSAGE
    return None


def _validate_content_matches_declared_type(
    file_bytes: bytes, filename: str, document_type: str
) -> None:
    if document_type not in _SHAPE_CHECKED_TYPES:
        return
    file_format = detect_format(file_bytes, filename)
    if file_format != "excel":
        return
    try:
        verdict = detect_document_type(file_bytes)
    except ValueError:
        detail = f"Could not read this file as a spreadsheet. It does not look like {_MISMATCH_LABEL.get(document_type, document_type)} or any other supported document type."
        logger.warning(
            "upload refused filename=%s reason=%s",
            filename,
            detail,
            extra={"upload_filename": filename, "refusal_reason": "unreadable_spreadsheet"},
        )
        raise HTTPException(status_code=422, detail=detail)
    if verdict != "unknown" and verdict != document_type:
        detail = f"This file was declared as {_MISMATCH_LABEL.get(document_type, document_type)}, but its content looks like {_MISMATCH_LABEL.get(verdict, verdict)} instead. Please re-upload it under the correct document type."
        logger.warning(
            "upload refused filename=%s reason=%s",
            filename,
            detail,
            extra={"upload_filename": filename, "refusal_reason": "content_type_mismatch"},
        )
        raise HTTPException(status_code=422, detail=detail)


def _content_mismatch_warning(file_bytes: bytes, filename: str, document_type: str) -> str | None:
    if document_type not in _SHAPE_CHECKED_TYPES:
        return None
    file_format = detect_format(file_bytes, filename)
    if file_format != "excel":
        return None
    try:
        verdict = detect_document_type(file_bytes)
    except ValueError:
        return None
    if verdict == "unknown" or verdict == document_type:
        return None
    declared_label = _MISMATCH_LABEL.get(document_type, document_type)
    actual_label = _MISMATCH_LABEL.get(verdict, verdict)
    return f"Type mismatch: '{filename}' is stored as {declared_label}, but its content looks like {actual_label} instead. This file was not parsed as {declared_label} — its extracted data will be wrong or missing, and any figures already on this deal from this document should not be relied on. Re-upload it under the correct document type to fix this."


@router.post("/deals/{deal_id}/documents", response_model=DocumentOut, status_code=201)
async def upload_document(
    deal_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    document_type: str = Form(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    deal = await get_owned_deal(deal_id, current_user, db)
    if document_type not in VALID_DOC_TYPES:
        detail = f"Invalid document_type. Must be one of: {VALID_DOC_TYPES}"
        logger.warning(
            "upload refused filename=%s reason=%s",
            file.filename,
            detail,
            extra={"upload_filename": file.filename, "refusal_reason": "invalid_document_type"},
        )
        raise HTTPException(status_code=400, detail=detail)
    file_bytes = await file.read()
    file_format = detect_format(file_bytes, file.filename or "unknown")
    pdf_t12_reason = _pdf_t12_refusal_reason(document_type, file_bytes)
    if pdf_t12_reason:
        logger.warning(
            "upload refused filename=%s reason=%s",
            file.filename,
            pdf_t12_reason,
            extra={"upload_filename": file.filename, "refusal_reason": "pdf_t12"},
        )
        raise HTTPException(status_code=400, detail=pdf_t12_reason)
    if settings.LLM_PROVIDER == "local" and document_type in _SHAPE_CHECKED_TYPES:
        if file_format == "excel":
            from services.local_sheet import prepare_local_sheet, SheetError

            try:
                await asyncio.to_thread(
                    prepare_local_sheet, file_bytes, file.filename or "unknown", document_type
                )
            except SheetError as exc:
                raise HTTPException(422, str(exc)) from exc
        elif not (document_type == "rent_roll" and is_pdf(file_bytes)):
            raise HTTPException(422, "Choose a supported Excel file, CSV or TSV.")
    else:
        _validate_content_matches_declared_type(
            file_bytes, file.filename or "unknown", document_type
        )
    result = await db.execute(
        select(Document).where(
            Document.deal_id == deal_id,
            Document.document_type == document_type,
            Document.is_latest == True,
        )
    )
    prev_docs = result.scalars().all()
    for prev in prev_docs:
        prev.is_latest = False
    doc = Document(
        id=uuid.uuid4(),
        deal_id=deal_id,
        document_type=document_type,
        file_name=file.filename or "upload",
        file_data=file_bytes,
        file_format=file_format,
        extraction_status="pending",
        uploaded_at=datetime.now(timezone.utc),
        uploaded_by=current_user.id,
        is_latest=True,
    )
    db.add(doc)
    uploaded_by_id = current_user.id
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        constraint = getattr(getattr(exc, "orig", None), "constraint_name", None)
        detail = f"This upload references a user record that no longer exists (uploaded_by={uploaded_by_id}). Constraint: {constraint or 'documents_uploaded_by_fkey'}."
        logger.warning(
            "upload refused filename=%s reason=%s",
            file.filename,
            detail,
            extra={"upload_filename": file.filename, "refusal_reason": "integrity_error"},
        )
        raise HTTPException(status_code=409, detail=detail)
    await db.refresh(doc)
    background_tasks.add_task(process_document, doc.id, deal_id, uploaded_by_id)
    return DocumentOut.model_validate(doc)


async def _dry_run_diff(doc: Document, deal_id: uuid.UUID, db: AsyncSession) -> dict:
    from services.excel_extractor import extract_excel_text
    from services.pdf_extractor import extract_pdf_text, detect_format
    from services.format_detector import detect_t12_format
    from services.t12_extractor import extract_t12_line_items
    from models.classification import ClassificationSession, ClassificationSessionItem

    if doc.document_type != "t12":
        return {
            "supported": False,
            "reason": f"dry run currently covers t12 only, not {doc.document_type!r}",
        }
    fmt = detect_format(doc.file_data, doc.file_name)
    pdf_t12_reason = _pdf_t12_refusal_reason(doc.document_type, doc.file_data)
    if pdf_t12_reason:
        return {"supported": False, "reason": pdf_t12_reason}
    if fmt in ("pdf_digital", "pdf_scanned"):
        text = extract_pdf_text(doc.file_data, fmt)
    elif fmt == "excel":
        source = doc.file_data
        if settings.LLM_PROVIDER == "local":
            from services.local_sheet import prepare_local_sheet, SheetError

            try:
                sheet = await asyncio.to_thread(
                    prepare_local_sheet, source, doc.file_name, doc.document_type
                )
            except SheetError as exc:
                raise HTTPException(422, str(exc)) from exc
            source = sheet.data
        text = extract_excel_text(source)
    else:
        return {"supported": False, "reason": f"unhandled file_format {fmt!r}"}
    source_format = detect_t12_format(text)
    parsed_raw = extract_t12_line_items(text, source_format)
    from services.seed_classifications import classify_by_gl, classify_by_name

    parsed, skipped = ([], [])
    for p in parsed_raw:
        code = (p.get("account_code") or "").strip()
        cat = classify_by_gl(code) if code else None
        if cat is None:
            cat = classify_by_name(p.get("name") or "")
        (skipped if cat == "SKIP" else parsed).append(p)
    sess_q = await db.execute(
        select(ClassificationSession)
        .where(ClassificationSession.deal_id == deal_id)
        .order_by(ClassificationSession.created_at.desc())
        .limit(1)
    )
    current = sess_q.scalar_one_or_none()
    existing = []
    if current:
        items_q = await db.execute(
            select(ClassificationSessionItem)
            .where(ClassificationSessionItem.session_id == current.id)
            .order_by(ClassificationSessionItem.display_order)
        )
        existing = list(items_q.scalars().all())

    def key(name, code):
        return f"{(code or '').strip()}|{(name or '').strip()}"

    old = {key(i.line_item_name, i.account_code): float(i.trailing_total or 0) for i in existing}
    new = {
        key(p["name"], p.get("account_code")): float(p.get("trailing_total") or 0) for p in parsed
    }
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = sorted((k for k in set(old) & set(new) if abs(old[k] - new[k]) > 0.01))
    return {
        "supported": True,
        "source_format": source_format,
        "current_session_id": str(current.id) if current else None,
        "current_item_count": len(existing),
        "parsed_item_count": len(parsed),
        "parsed_before_skip_filter": len(parsed_raw),
        "skipped_as_subtotal": len(skipped),
        "current_total": round(sum(old.values()), 2),
        "parsed_total": round(sum(new.values()), 2),
        "added": [{"key": k, "total": round(new[k], 2)} for k in added],
        "removed": [{"key": k, "total": round(old[k], 2)} for k in removed],
        "changed": [{"key": k, "from": round(old[k], 2), "to": round(new[k], 2)} for k in changed],
        "counts": {"added": len(added), "removed": len(removed), "changed": len(changed)},
        "committed": False,
    }


@router.post("/deals/{deal_id}/documents/{doc_id}/reprocess")
async def reprocess_document(
    deal_id: uuid.UUID,
    doc_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    dry_run: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    await get_owned_deal(deal_id, current_user, db)
    doc = await db.get(Document, doc_id)
    if not doc or doc.deal_id != deal_id:
        raise HTTPException(status_code=404, detail="Document not found")
    if dry_run:
        diff = await _dry_run_diff(doc, deal_id, db)
        diff["document_status_at_preview"] = doc.extraction_status
        return diff
    pdf_t12_reason = _pdf_t12_refusal_reason(doc.document_type, doc.file_data)
    if pdf_t12_reason:
        doc.extraction_status = "failed"
        doc.extraction_error = pdf_t12_reason
        await db.commit()
        await db.refresh(doc)
        return DocumentStatusOut(
            id=doc.id,
            status=doc.extraction_status,
            error=doc.extraction_error,
            warning=doc.extraction_warning,
        )
    if doc.extraction_status in ("pending", "processing"):
        raise HTTPException(
            status_code=409,
            detail=f"Document is already {doc.extraction_status}. Wait for it to finish.",
        )
    doc.extraction_status = "pending"
    doc.extraction_error = None
    doc.extraction_warning = _content_mismatch_warning(
        doc.file_data, doc.file_name, doc.document_type
    )
    await db.commit()
    await db.refresh(doc)
    background_tasks.add_task(process_document, doc.id, deal_id, current_user.id)
    return DocumentStatusOut(
        id=doc.id,
        status=doc.extraction_status,
        error=doc.extraction_error,
        warning=doc.extraction_warning,
    )


@router.get("/deals/{deal_id}/documents", response_model=list[DocumentOut])
async def list_documents(
    deal_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    deal = await get_owned_deal(deal_id, current_user, db)
    result = await db.execute(
        select(Document).where(Document.deal_id == deal_id).order_by(Document.uploaded_at.desc())
    )
    docs = result.scalars().all()
    summaries = [DocumentOut.model_validate(d) for d in docs]
    if settings.LLM_PROVIDER == "local":
        from services.processing_progress import progress

        for summary in summaries:
            summary.processing_detail = progress.get(summary.id)
    return summaries


@router.get("/deals/{deal_id}/documents/{doc_id}/status", response_model=DocumentStatusOut)
async def get_document_status(
    deal_id: uuid.UUID,
    doc_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await get_owned_deal(deal_id, current_user, db)
    doc = await db.get(Document, doc_id)
    if not doc or doc.deal_id != deal_id:
        raise HTTPException(status_code=404, detail="Document not found")
    return DocumentStatusOut(
        id=doc.id,
        status=doc.extraction_status,
        error=doc.extraction_error,
        warning=doc.extraction_warning,
    )


@router.get("/deals/{deal_id}/documents/{document_id}/content")
async def get_document_content(
    deal_id: uuid.UUID,
    document_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    await get_owned_deal(deal_id, current_user, db)
    doc = await db.get(Document, document_id)
    if not doc or doc.deal_id != deal_id:
        raise HTTPException(status_code=404, detail="Document not found")
    return Response(
        content=doc.file_data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(doc.file_name, safe="")
        },
    )


@router.delete("/deals/{deal_id}/documents/{doc_id}", status_code=204)
async def delete_document(
    deal_id: uuid.UUID,
    doc_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await get_owned_deal(deal_id, current_user, db)
    doc = await db.get(Document, doc_id)
    if not doc or doc.deal_id != deal_id:
        raise HTTPException(status_code=404, detail="Document not found")
    if settings.LLM_PROVIDER == "local" and doc.extraction_status in ("pending", "processing"):
        raise HTTPException(409, "Wait for processing to finish before removing a document.")
    await db.delete(doc)
    if settings.LLM_PROVIDER == "local":
        await db.flush()
        await refresh_after_delete(db, deal_id, doc, current_user.id)
    await db.commit()


async def refresh_after_delete(db, deal_id, doc, user_id):
    from sqlalchemy import delete, update
    from models.classification import ClassificationSession, ClassificationSessionItem
    from models.flag import Flag
    from models.snapshot import ModelSnapshot
    from models.expense_comp import ExpenseComp
    from models.extraction import Extraction
    from services.classification_review import _refresh
    from services.model_populator import build_luckysheet_json

    if doc.is_latest:
        previous = await db.scalar(
            select(Document)
            .where(Document.deal_id == deal_id, Document.document_type == doc.document_type)
            .order_by(Document.uploaded_at.desc())
            .limit(1)
        )
        if previous:
            previous.is_latest = True
    deal = await db.get(Deal, deal_id)
    if doc.document_type == "rent_roll":
        deal.unit_type_mapping = None
        from services.local_desc1_memory import restore_floor_plans

        await restore_floor_plans(db, deal)
    if doc.document_type in ("rent_roll", "om"):
        await db.execute(delete(Flag).where(Flag.deal_id == deal_id, Flag.flag_type == "conflict"))
    deal.last_updated = datetime.now(timezone.utc)
    session = await db.scalar(
        select(ClassificationSession)
        .where(ClassificationSession.deal_id == deal_id)
        .order_by(ClassificationSession.created_at.desc())
        .limit(1)
    )
    if session:
        items = list(
            await db.scalars(
                select(ClassificationSessionItem)
                .where(ClassificationSessionItem.session_id == session.id)
                .order_by(ClassificationSessionItem.display_order)
            )
        )
        await _refresh(db, deal, session, items, user_id, editing=True)
    else:
        await db.execute(
            delete(ExpenseComp).where(ExpenseComp.deal_id == deal_id, ExpenseComp.source == "deal")
        )
        await db.execute(
            update(ModelSnapshot).where(ModelSnapshot.deal_id == deal_id).values(is_active=False)
        )
        data = {}
        for old in await db.scalars(
            select(Extraction)
            .where(Extraction.deal_id == deal_id)
            .order_by(Extraction.created_at.desc())
        ):
            data.setdefault(old.document_type, old.extracted_data)
        if data:
            db.add(
                ModelSnapshot(
                    deal_id=deal_id,
                    created_by=user_id,
                    snapshot_name="Remaining documents",
                    template_id=deal.active_template_id,
                    is_active=True,
                    luckysheet_json=build_luckysheet_json(
                        data.get("rent_roll"), data.get("t12"), data.get("om")
                    ),
                )
            )
