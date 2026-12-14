from collections import defaultdict
from typing import Literal
from uuid import UUID
from io import BytesIO
import json
import re
from zipfile import ZipFile
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import AsyncSession
from database import get_db
from routers.auth import get_current_user
from routers.models import _CATEGORY_LABELS
from routers.deps import get_owned_deal
from services.classification_memory import effective_scope, project_rows, write_decisions
from services.classification_review import _review_lock
from services.t12_profiles import code_key, target_context
from services.seed_classifications import THE_21_CATEGORIES, normalize

router = APIRouter(prefix="/my/classifications")
categories = {normalize(c): c for c in THE_21_CATEGORIES}
categories.update(
    {normalize(label): key for key, label in _CATEGORY_LABELS.items() if key in THE_21_CATEGORIES}
)


def parse(data):
    with ZipFile(BytesIO(data)) as archive:
        if sum((i.file_size for i in archive.infolist())) > 250 * 1024**2:
            raise ValueError("Workbook too large")
    wb = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
    try:
        sheet = next(
            (
                s
                for s in wb
                if re.sub("[^a-z0-9]", "", s.title.casefold()) in {"t12", "t12incomestatement"}
            ),
            None,
        )
        if sheet is None or (sheet.max_row or 0) > 100000:
            raise ValueError("Missing T12 sheet or too many rows")
        pairs = defaultdict(list)
        skipped = 0
        header = None
        for number, row in enumerate(
            sheet.iter_rows(max_col=48, max_row=sheet.max_row or 100000, values_only=True), 1
        ):
            if not header:
                if number > 50:
                    break
                cols = [normalize(c) for c in row]
                name = next(
                    (
                        i
                        for i, c in enumerate(cols)
                        if c in ("category", "line item", "line item name")
                    ),
                    None,
                )
                kind = next(
                    (i for i, c in enumerate(cols) if c in ("assignment", "classification")), None
                )
                if name is not None and kind is not None and (name != kind):
                    header = (name, kind)
                continue
            label, raw = (row[header[0]], row[header[1]])
            if label is None and raw is None:
                continue
            cat = categories.get(normalize(raw))
            if (
                not isinstance(label, str)
                or not 0 < len(label.strip()) <= 256
                or label.lstrip().startswith("=")
                or (not cat)
                or re.match("^(?:sub)?total\\b", normalize(label))
            ):
                skipped += 1
                continue
            pairs[normalize(label)].append((number, label.strip(), cat))
        if not header:
            raise ValueError("Missing header")
        unique = []
        for key, entries in pairs.items():
            if len({v for _, _, v in entries}) > 1:
                skipped += len(entries)
                continue
            skipped += len(entries) - 1
            number, label, cat = entries[0]
            unique.append({"row": number, "name": label, "category": cat})
        return {"sheet": sheet.title, "rows": unique, "skipped": skipped}
    finally:
        wb.close()


async def read_file(file):
    import asyncio

    if not (file.filename or "").lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(422, "Choose a reviewed .xlsx or .xlsm workbook.")
    try:
        data = await file.read(48 * 1024**2 + 1)
        if len(data) > 48 * 1024**2:
            raise ValueError("Workbook too large")
        return await asyncio.to_thread(parse, data)
    except Exception:
        raise HTTPException(
            422, "Use a reviewed workbook with a T12 sheet and CATEGORY and Assignment columns."
        )


async def _scope_rows(result, db, user, deal_id, scope):
    profile, codes = await target_context(db, deal_id)
    old = await project_rows(db, user.id, deal_id)
    result["context"] = profile.description if profile else None
    result["scope"] = effective_scope(scope, profile)
    accepted = []
    for row in result["rows"]:
        key = normalize(row["name"])
        matches = codes.get(key, set())
        if len(matches) > 1:
            result["skipped"] += 1
            continue
        code = next(iter(matches), None)
        previous = sorted(
            {m.assigned_category for m, _ in old[key, code_key(code)] or old[key, None]}
        )
        row["status"] = (
            "new" if not previous else "same" if previous == [row["category"]] else "conflict"
        )
        row["previous"] = previous
        row["scope"] = result["scope"] if matches else "project"
        row["matched"] = bool(matches)
        accepted.append(row)
    result["rows"] = accepted
    return (profile, codes, old)


@router.post("/preview-workbook")
async def preview(
    file: UploadFile = File(...),
    deal_id: UUID = Form(...),
    scope: Literal["project", "compatible"] = Form("compatible"),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    await get_owned_deal(deal_id, user, db)
    result = await read_file(file)
    await _scope_rows(result, db, user, deal_id, scope)
    return result


@router.post("/import-workbook")
async def save(
    file: UploadFile = File(...),
    selection: str = Form(...),
    deal_id: UUID = Form(...),
    scope: Literal["project", "compatible"] = Form("compatible"),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    await get_owned_deal(deal_id, user, db)
    result = await read_file(file)
    count = 0
    project_only = 0
    async with _review_lock:
        profile, codes, old = await _scope_rows(result, db, user, deal_id, scope)
        allowed = {r["row"]: r for r in result["rows"]}
        try:
            ids = json.loads(selection)
            if (
                not isinstance(ids, list)
                or not ids
                or any((type(i) is not int or i not in allowed for i in ids))
                or (len(set(ids)) != len(ids))
            ):
                raise ValueError()
        except ValueError:
            raise HTTPException(422, "Select valid, distinct rows from the preview.")
        for number in ids:
            row = allowed[number]
            key = normalize(row["name"])
            matches = codes.get(key, set())
            code = next(iter(matches), None)
            target = profile if matches else None
            previous = old[key, code_key(code)]
            if (
                row["status"] == "same"
                and len(previous) == 1
                and (previous[0][1].scope == row["scope"])
                and (previous[0][1].profile_id == (target.id if target else None))
            ):
                continue
            await write_decisions(
                db,
                old,
                user.id,
                deal_id,
                target,
                row["scope"],
                row["name"],
                code,
                {row["category"]},
                "Reviewed Excel assignment",
            )
            count += 1
            project_only += row["scope"] == "project"
        await db.commit()
    return {"imported": count, "project_only": project_only}
