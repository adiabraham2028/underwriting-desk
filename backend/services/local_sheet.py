import csv
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
from itertools import zip_longest
from pathlib import Path
import re
from zipfile import ZipFile
from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from services.excel_extractor import detect_workbook_format
from services.rent_roll_structural import _CONCEPT_ALIASES, _REQUIRED_CONCEPTS, _is_rollup_stop
from services.t12_extractor import MONTH_LABELS, _MONTH_WORD


class SheetError(ValueError):
    pass


@dataclass
class PreparedSheet:
    data: bytes
    filename: str
    layout: dict
    warning: str | None


def _text(value):
    return "" if value is None else str(value).strip()


def _norm(value):
    return " ".join(_text(value).casefold().replace("_", " ").split())


def _trim(values):
    while values and (not _text(values[-1])):
        values.pop()
    return values


def _rows(source):
    result = []
    cells = 0
    for row in source:
        if len(result) >= 100000 or len(row) > 2048:
            raise SheetError(
                "The sheet is too large. Export just the needed table with unused columns removed."
            )
        values = _trim(list(row))
        cells += len(values)
        if cells > 1000000 or any((isinstance(c, str) and len(c) > 32767 for c in values)):
            raise SheetError("Export just the financial table in a smaller workbook.")
        result.append(values)
    return result


def _excel_values(sheet):
    for row in sheet.iter_rows():
        result = []
        for cell in row:
            value = cell.value
            if type(value) in (int, float) and value >= 0 and (value == int(value)):
                mask = (cell.number_format or "").replace(chr(92), "")
                if re.fullmatch("0{2,}(?:-0{2,})?", mask):
                    digits = str(int(value)).zfill(mask.count("0"))
                    if "-" in mask:
                        width = len(mask.split("-")[1])
                        value = digits[:-width] + "-" + digits[-width:]
                    else:
                        value = digits
            result.append(value)
        yield result


def _sheets(data, ext):
    if ext in ("csv", "tsv"):
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = data.decode("utf-16")
        else:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("cp1252")
        if "\x00" in text:
            raise SheetError("Export this table as UTF-8 CSV or Excel.")
        delimiter = "\t" if ext == "tsv" else ","
        hint = re.match("^sep=([,;\\t])\\r?\\n", text, re.I)
        if hint:
            delimiter, text = (hint[1], text[hint.end() :])
        elif ext == "csv":
            sample = text[:65536].splitlines()[:120]
            if any((line.count("\t") >= 2 for line in sample)):
                delimiter = "\t"
            elif any((line.count(";") >= 2 and line.count(",") < 2 for line in sample)):
                delimiter = ";"
        yield (
            "Data",
            _rows(csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)),
            set(),
        )
        return
    if detect_workbook_format(data) == "xls":
        import xlrd

        book = xlrd.open_workbook(file_contents=data, on_demand=True)
        try:
            for name in book.sheet_names():
                sheet = book.sheet_by_name(name)
                if sheet.visibility == 0:

                    def values(row):
                        for cell in row:
                            if cell.ctype == xlrd.XL_CELL_DATE:
                                yield xlrd.xldate_as_datetime(cell.value, book.datemode)
                            elif cell.ctype == xlrd.XL_CELL_ERROR:
                                yield "#VALUE!"
                            elif cell.ctype == xlrd.XL_CELL_NUMBER and cell.value.is_integer():
                                yield int(cell.value)
                            else:
                                yield cell.value

                    yield (
                        name,
                        _rows((list(values(sheet.row(i))) for i in range(sheet.nrows))),
                        set(),
                    )
                book.unload_sheet(name)
        finally:
            book.release_resources()
        return
    with ZipFile(BytesIO(data)) as archive:
        if sum((part.file_size for part in archive.infolist())) > 256 * 1024**2:
            raise SheetError("Workbook expands beyond 256 MB. Export just the needed table.")
    book = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
    cached = None
    try:
        for sheet in book.worksheets:
            if sheet.sheet_state != "visible":
                continue
            if (sheet.max_row or 0) > 100000 or (sheet.max_column or 0) > 2048:
                raise SheetError(
                    "Remove unused rows and columns, then try importing the workbook again."
                )
            rows = _rows(_excel_values(sheet))
            formulas = {
                (i, j)
                for i, row in enumerate(rows)
                for j, v in enumerate(row)
                if isinstance(v, str) and v.startswith("=")
            }
            if formulas:
                if cached is None:
                    cached = load_workbook(
                        BytesIO(data), read_only=True, data_only=True, keep_links=False
                    )
                rows = _rows(_excel_values(cached[sheet.title]))
                formulas = {
                    (i, j)
                    for i, j in formulas
                    if i >= len(rows) or j >= len(rows[i]) or rows[i][j] is None
                }
            yield (sheet.title, rows, formulas)
    finally:
        book.close()
        if cached:
            cached.close()


def _date(value):
    if isinstance(value, date):
        return value
    s = _text(value)
    if re.fullmatch("\\d{4}-\\d{1,2}-\\d{1,2}(?:[ T]00:00:00)?", s):
        s = s[:10].strip()
    for pattern in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%m/%d/%Y",
        "%m-%d-%Y",
        "%m/%d/%y",
        "%m-%d-%y",
        "%d-%b-%Y",
        "%d-%b-%y",
        "%b %d, %Y",
        "%B %d, %Y",
    ):
        try:
            return datetime.strptime(s, pattern).date()
        except ValueError:
            pass
    return None


def _month(value):
    if isinstance(value, date):
        return (value.year, value.month)
    if not isinstance(value, str):
        return None
    s = _norm(value).replace("sept.", "sep").replace("sept ", "sep ")
    s = re.sub("^(?:actuals?|month ending)\\s+", "", s)
    s = re.sub("\\s+(?:actuals?|\\(actuals?\\))$", "", s)
    match = re.fullmatch("([a-z]{3,9})\\.?[\\s/'-]*(\\d{2}|\\d{4})?", s)
    if match and match[1] in _MONTH_WORD:
        year = int(match[2]) if match[2] else None
        if year is not None and year < 100:
            year += 2000
        return (year, _MONTH_WORD[match[1]])
    match = re.fullmatch("(\\d{4})[-/ .](\\d{1,2})", s)
    if match and 1 <= int(match[2]) <= 12:
        return (int(match[1]), int(match[2]))
    match = re.fullmatch("(\\d{1,2})[-/ .](\\d{2}|\\d{4})", s)
    if match and 1 <= int(match[1]) <= 12:
        return (int(match[2]) + (2000 if len(match[2]) == 2 else 0), int(match[1]))
    if len(s) >= 6 and re.search("\\d[/-]\\w+[/-]\\d|\\d, 20", s):
        d = _date(s)
        if d:
            return (d.year, d.month)
    return None


def _amount(value, row):
    s = _text(value).replace("\xa0", "").replace("\u202f", "").replace("−", "-")
    if s.lower() in {"", "-", "–", "—", "n/a", "na", "nil", "none", "."}:
        return None
    s = s.replace("$", "").strip()
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1].strip()
    elif s.endswith("-"):
        s = "-" + s[:-1]
    if not re.fullmatch("[+-]?(?:(?:\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.\\d*)?|\\.\\d+)", s):
        raise SheetError(
            f"Row {row} has an unreadable amount. Use numbers, U.S. dollar amounts or parentheses for negatives."
        )
    try:
        return Decimal(s.replace(",", ""))
    except InvalidOperation as exc:
        raise SheetError(f"Check the numeric value on row {row}.") from exc


_TOTAL = {
    "total",
    "totals",
    "annual",
    "annual total",
    "total actual",
    "total actuals",
    "t12",
    "t-12",
    "ttm",
    "trailing 12",
    "trailing 12 months",
    "12 month total",
    "12 mo. trailing",
    "12 mo total",
    "grand total",
}
_CODE = {
    "gl",
    "gl #",
    "gl code",
    "gl number",
    "gl account",
    "g/l",
    "g/l code",
    "account #",
    "account code",
    "account number",
    "account no",
    "acct #",
    "acct",
    "code",
    "account id",
    "mri code",
    "gl acct",
    "gl account number",
    "gl account code",
    "g/l account",
    "gl no",
    "acct no",
    "acct number",
}
_DESC = {
    "description",
    "line item",
    "line item name",
    "account name",
    "account description",
    "gl description",
    "gl name",
    "category",
    "name",
    "item",
    "description of account",
    "account title",
    "label",
    "expense",
}


def _t12_header(row):
    months = [(i, m) for i, cell in enumerate(row) if (m := _month(cell))]
    if len(months) >= 9:
        return ("t12_wide", months)
    cols = [_norm(c) for c in row]
    if (
        set(cols) & (_DESC | _CODE | {"account"})
        and set(cols) & {"period", "month", "month ending", "date"}
        and set(cols) & {"actual", "amount", "actual amount", "value"}
    ):
        return ("t12_long", None)


def _only(values, what):
    if len(values) > 1:
        raise SheetError(
            f"More than one {what} column. Keep one clearly labeled column and try again."
        )
    return values[0] if values else None


def _find(headers, names, what):
    return _only([i for i, name in enumerate(headers) if name in names], what)


def _chronological(pairs):
    msg = "Include exactly 12 consecutive month columns with no duplicates or gaps, such as Jun 2025 through May 2026."
    if len(pairs) != 12:
        raise SheetError(msg)
    bare = [year is None for _, (year, _) in pairs]
    if any(bare) and (not all(bare)):
        raise SheetError(msg)
    orders = [pairs, pairs[::-1]]
    if not any(bare):
        orders.append(sorted(pairs, key=lambda pair: pair[1]))
    for order in orders:
        if all(
            (
                m % 12 + 1 == n and (y is None or y + int(m == 12) == z)
                for (_, (y, m)), (_, (z, n)) in zip(order, order[1:])
            )
        ):
            return order
    raise SheetError(msg)


def _get(row, index):
    return row[index] if index is not None and index < len(row) else None


def _labels(headers, first_month, rows):
    desc = _find(headers, _DESC, "line item name")
    code = _find(headers, _CODE, "account code")
    account = _find(headers, {"account"}, "account")
    if account is not None:
        if desc is None:
            desc = account
        elif code is None:
            code = account
        else:
            raise SheetError("Keep one account code and one line item description column.")
    if desc is None and first_month:
        candidates = [
            j
            for j in range(first_month)
            if j != code and (not headers[j] in _TOTAL) and any((_text(_get(r, j)) for r in rows))
        ]
        if len(candidates) == 2 and code is None:
            a, b = candidates
            looks_code = lambda j: any(
                (re.fullmatch("\\d+(?:[.-]\\d+)*", _text(_get(r, j))) for r in rows)
            )
            if looks_code(a) != looks_code(b):
                code, desc = (a, b) if looks_code(a) else (b, a)
        elif len(candidates) == 1:
            desc = candidates[0]
    if desc is None and code is not None and any((_joined_label(_get(r, code))[0] for r in rows)):
        code, desc = (None, code)
    if desc is None:
        raise SheetError(
            "Label the line item or account description column so it can be identified."
        )
    return (code, desc)


def _joined_label(value):
    match = re.fullmatch(
        "(\\s*)(\\d{5}-\\d{4})(?:\\s+[-–—:]?\\s*|[:|]\\s*)(\\S.+|\\S)", str(value or "")
    )
    return (match[2], match[1] + match[3]) if match else (None, value)


def _mark_combined(layout, rows, code, desc):
    if any(
        (
            not _text(_get(row, code))
            and (
                _joined_label(_get(row, desc))[0]
                or re.match("^\\d+(?:[.-]\\d+)+\\s+-\\s+\\S", _text(_get(row, desc)))
            )
            for row in rows
        )
    ):
        layout["headers"][desc] += " <combined account and description>"


def _wide(rows, idx, layout, formulas, months):
    headers = layout["headers"]
    ordered = _chronological(months)
    code, desc = _labels(headers, months[0][0], rows[idx + 1 :])
    total = _find(headers, _TOTAL, "annual total")
    if total is None and len(headers) > months[-1][0] + 1 and (not headers[months[-1][0] + 1]):
        possible = months[-1][0] + 1
        if any((_text(_get(r, possible)) for r in rows[idx + 1 :])):
            raise SheetError(
                "Label the annual total column or remove unlabeled values after the 12 months."
            )
    if code is not None and (not headers[code]):
        headers[code] = "<account>"
    if not headers[desc]:
        headers[desc] = "<description>"
    _mark_combined(layout, rows[idx + 1 :], code, desc)
    for j, _ in months:
        headers[j] = "<month>"
    if ordered != months:
        layout["family"] += "_order_" + "-".join((str(j) for j, _ in ordered))
        layout.setdefault("notices", []).append(
            "The source months were reordered chronologically using their headings."
        )
    if any(
        (i > idx and j in {code, desc, total, *(col for col, _ in months)} for i, j in formulas)
    ):
        raise SheetError(
            "Some T12 formulas have no saved results. Recalculate in Excel and save, or export the values as CSV."
        )
    rounded = []
    if ordered[0][1][0] is None:
        layout.setdefault("notices", []).append(
            "Month names have no year. Verify the reporting year before relying on dates."
        )
    projected = rows[:idx] + [
        [
            "Account",
            "Description",
            *[MONTH_LABELS[m - 1] + (f" {y}" if y else "") for _, (y, m) in ordered],
            "Total",
        ]
    ]
    for i, row in enumerate(rows[idx + 1 :], idx + 2):
        if any((_text(c) for c in row[len(headers) :])):
            raise SheetError(
                f"Row {i} has values beyond the column headings. Check delimiters or add the missing headings."
            )
        if row and all((not _text(c) or re.fullmatch("[-—–=]{2,}", _text(c)) for c in row)):
            projected.append([])
            continue
        line = _get(row, desc)
        acct = _get(row, code)
        if not _text(acct):
            acct, line = _joined_label(line)
        amounts = [_amount(_get(row, j), i) for j, _ in ordered]
        printed = _amount(_get(row, total), i)
        if printed is None and all((x is None for x in amounts)):
            projected.append([acct, line])
            continue
        if not _text(line) and (not _text(acct)):
            if any(amounts) or printed:
                raise SheetError(
                    f"Row {i} has amounts but no account or description. Label the row first."
                )
            projected.append([])
            continue
        if not _text(line):
            line = acct
        calculated = sum((value or 0 for value in amounts))
        if printed is not None and printed != calculated:
            tolerance = Decimal("0.06")
            if all((x is None or x == int(x) for x in amounts)) and printed == int(printed):
                tolerance = Decimal("0.50") * sum((value is not None for value in amounts))
            if abs(calculated - printed) > tolerance:
                raise SheetError(
                    f"Row {i} does not reconcile. Its months add to {calculated:,.2f}, but the printed total is {printed:,.2f}."
                )
            rounded.append(f"Row {i} · months {calculated:,.2f} · printed {printed:,.2f}")
        projected.append(
            [
                acct,
                line,
                *[format(v or 0, "f") for v in amounts],
                format(printed if printed is not None else calculated, "f"),
            ]
        )
    if rounded:
        layout.setdefault("notices", []).append(
            f"Check {len(rounded)} small differences between monthly sums and printed totals. Printed totals were retained.\n"
            + "\n".join(rounded)
        )
    return projected


def _long(rows, idx, layout, formulas):
    headers = layout["headers"]
    period = _find(headers, {"period", "month", "month ending", "date"}, "month")
    amount = _find(headers, {"amount", "value", "actual", "actual amount"}, "amount")
    code, desc = _labels(headers, 0, rows[idx + 1 :])
    _mark_combined(layout, rows[idx + 1 :], code, desc)
    if any((i > idx and j in {code, desc, period, amount} for i, j in formulas)):
        raise SheetError("Recalculate formulas and save the results before importing.")
    months = set()
    grouped = {}
    for n, row in enumerate(rows[idx + 1 :], idx + 2):
        if not row:
            continue
        acct, line = (_get(row, code), _get(row, desc))
        if not _text(acct):
            acct, line = _joined_label(line)
        key = (_text(acct), _text(line))
        month = _month(_get(row, period))
        if not key[1] or not month or (not month[0]) or (len(row) > len(headers)):
            raise SheetError(
                f"Row {n} needs one account description, month with year and actual amount."
            )
        value = _amount(_get(row, amount), n)
        series = grouped.setdefault(key, {})
        if month in series or value is None:
            raise SheetError(
                f"Row {n} repeats a month or omits its amount. Include one explicit value per account and month."
            )
        series[month] = value
        months.add(month)
    order = _chronological(list(enumerate(sorted(months))))
    if any((len(series) != 12 for series in grouped.values())):
        raise SheetError(
            "Each account needs a value in all 12 months. Enter 0 for months without activity."
        )
    projected = [
        ["Account", "Description", *[f"{MONTH_LABELS[m - 1]} {y}" for _, (y, m) in order], "Total"]
    ]
    for (account, name), series in grouped.items():
        projected.append(
            [
                account,
                name,
                *[format(series[month], "f") for _, month in order],
                format(sum(series.values()), "f"),
            ]
        )
    return projected


_RR = {alias: concept for concept, aliases in _CONCEPT_ALIASES.items() for alias in aliases}
for _key, _aliases in {
    "unit_id": (
        "unit id",
        "unit#",
        "apt",
        "apt.",
        "apt #",
        "apartment",
        "apartment #",
        "apartment number",
        "unit no.",
        "unit num",
        "door",
        "unit / bldg",
        "building-unit",
        "bldg / unit",
    ),
    "unit_type": (
        "plan",
        "plan code",
        "plan type",
        "plan name",
        "floor plan",
        "floorplan",
        "floor plan code",
        "floorplan code",
        "unit type code",
        "layout",
        "type",
        "unit plan",
        "floor plan name",
    ),
    "status": (
        "occupancy",
        "occupancy status",
        "lease status",
        "occupied?",
        "occupied",
        "unit occupancy",
    ),
    "market_rent": (
        "market",
        "market rate",
        "market rent ($)",
        "monthly market rent",
        "market rental rate",
        "market monthly rent",
        "market rent/mo",
        "market rent per month",
        "asking rent",
        "mkt rent",
    ),
    "actual_rent": (
        "current rent",
        "contract rent",
        "lease rent",
        "leased rent",
        "monthly rent",
        "base rent",
        "in place rent",
        "in-place rent",
        "rent",
        "current monthly rent",
        "rent amount",
        "rent ($)",
    ),
    "sqft": (
        "sq. ft.",
        "sq. ft",
        "sqft.",
        "square footage",
        "sq ft.",
        "sq.ft.",
        "sq footage",
        "sq. footage",
        "area",
        "area (sf)",
        "size (sf)",
        "unit size (sf)",
        "unit sf",
        "living area",
        "square feet (sf)",
    ),
    "move_in": ("movein", "move-in date", "move in date"),
    "move_out": ("moveout", "move-out date", "move out date"),
    "lease_expiration": (
        "lease end",
        "lease end date",
        "lease expiration date",
        "lease expires",
        "expiration",
    ),
}.items():
    _RR.update(dict.fromkeys(_aliases, _key))
_CANONICAL = {name: sorted(keys)[0] for name, keys in _CONCEPT_ALIASES.items()}
_CANONICAL.update(unit_id="Unit", market_rent="Market Rent", status="Status")
_STATUSES = {
    "occ": "Occupied",
    "occ.": "Occupied",
    "vac": "Vacant",
    "vac.": "Vacant",
    "o": "Occupied",
    "v": "Vacant",
    "occupied - notice": "Notice to vacate",
    "notice": "Notice to vacate",
    "occupied on notice": "Notice to vacate",
    "occupied no notice": "Occupied",
    "vacant unrented": "Vacant",
    "vacant rented": "Vacant",
}


def _rr_header(headers):
    keys = [_RR.get(h) for h in headers]
    if not _REQUIRED_CONCEPTS.issubset(keys):
        return None
    if keys.count("unit_type") > 1:
        keys = [None if h in ("plan name", "floor plan name") else k for h, k in zip(headers, keys)]
    if "name" in headers and any((h != "name" and k == "status" for h, k in zip(headers, keys))):
        keys = [None if h == "name" else k for h, k in zip(headers, keys)]
    return keys


_PLAN_ATTRIBUTES = {
    "bed",
    "beds",
    "br",
    "bedroom",
    "bedrooms",
    "# beds",
    "bed count",
    "bath",
    "baths",
    "ba",
    "bathroom",
    "bathrooms",
    "# baths",
    "bath count",
    "beds/baths",
    "bed/bath",
    "unit designation",
    "plan name",
    "floor plan name",
    "rent restriction",
    "restriction",
    "income restriction",
    "ami",
    "ami %",
    "% ami",
    "affordability",
    "program",
    "qualifier",
}


def _rr(rows, idx, layout, formulas, detail):
    start, keys = detail
    headers = layout["headers"]
    if "lease rent" in headers and "rent" in headers and ("total billing" in headers):
        keys[headers.index("rent")] = None
    for key in set(keys) - {None}:
        if keys.count(key) > 1:
            raise SheetError(
                f"Two columns could be {_CANONICAL[key]}. Keep only one and import again."
            )
    traits = [j for j, title in enumerate(headers) if title in _PLAN_ATTRIBUTES and (not keys[j])]
    details = defaultdict(set)
    if any((i >= start and (_get(keys, j) or j in traits) for i, j in formulas)):
        raise SheetError(
            "Some rent roll formulas lack saved values. Recalculate in Excel and save, or export as CSV."
        )
    cols = {key: j for j, key in enumerate(keys) if key}
    normalized = [_CANONICAL.get(key) or "Other field" for key in keys]
    if headers[cols["status"]] == "name":
        normalized[cols["status"]] = "Name"
    if "charge_code" in cols:
        layout["family"] += "_charges"
    if "charge_code" not in cols and "actual_rent" in cols and ("scheduled_charges" in cols):
        raise SheetError(
            "Choose one current rent column. Both actual rent and scheduled charges are present."
        )
    preamble = [r for r in rows[:idx] if any(("as of" in _norm(c) for c in r))][:4]
    out = preamble + [normalized]
    seen = set()
    for n, row in enumerate(rows[start:], start + 1):
        if not row:
            continue
        row = list(row)
        uid = _text(_get(row, cols["unit_id"]))
        status = _norm(_get(row, cols["status"]))
        if _is_rollup_stop(row) or (
            not status and _norm(uid) in {"total", "totals", "grand total"}
        ):
            out.extend(rows[n - 1 :])
            break
        if not status and uid:
            if _text(_get(row, cols["market_rent"])) and (
                not _norm(uid).startswith(("total", "summary"))
            ):
                raise SheetError(
                    f"Row {n} has a rent but no occupancy status. Fill in occupied or vacant."
                )
            out.append(row)
            continue
        if not uid and any((_norm(v) in {"total", "totals"} for v in row)):
            out.extend(rows[n - 1 :])
            break
        if status and (not uid) and ("charge_code" not in cols):
            raise SheetError(f"Row {n} has a status but no unit number.")
        if uid and status:
            if (
                uid in seen
                and "charge_code" not in cols
                and (headers[cols["status"]] != "name")
                and (
                    status
                    not in {"applicant", "former resident", "former applicant", "pending renewal"}
                )
            ):
                raise SheetError(
                    f"Unit {uid} appears more than once. Use a unique building-unit ID for every apartment."
                )
            seen.add(uid)
            if traits:
                raw = _norm(_get(row, cols.get("unit_type")))
                shape = tuple((_norm(_get(row, j)) for j in traits))
                if raw:
                    details[raw].add(shape)
            if headers[cols["status"]] in {"occupied?", "occupied"}:
                status = {
                    "true": "occupied",
                    "yes": "occupied",
                    "y": "occupied",
                    "1": "occupied",
                    "false": "vacant",
                    "no": "vacant",
                    "n": "vacant",
                    "0": "vacant",
                }.get(status, status)
            row[cols["status"]] = _STATUSES.get(
                status, status if headers[cols["status"]] != "name" else row[cols["status"]]
            )
        for key in (
            "market_rent",
            "actual_rent",
            "sqft",
            "amount",
            "scheduled_charges",
            "resident_deposit",
            "other_deposit",
        ):
            j = cols.get(key)
            if j is not None and j < len(row) and _text(row[j]):
                row[j] = _amount(row[j], n)
        for key in ("move_in", "move_out", "lease_expiration"):
            j = cols.get(key)
            if j is not None and j < len(row) and isinstance(row[j], str) and _text(row[j]):
                parsed = _date(row[j])
                if parsed:
                    row[j] = parsed.isoformat()
        out.append(row)
    if traits:
        layout["plan_details"] = {}
        for code, shapes in details.items():
            shape = next(iter(shapes))
            reliable = len(shapes) == 1 and all(shape)
            layout["plan_details"][code] = (
                hashlib.sha256(json.dumps(shape).encode()).hexdigest() if reliable else None
            )
    return out


def _split_dates(rows):
    split = []
    for i in range(len(rows) - 1):
        row = rows[i]
        if len(row) < 12:
            continue
        if not any(
            (
                isinstance(v, str)
                and re.fullmatch("[a-zA-Z]{3,9}\\.?", v.strip())
                and (v.strip().rstrip(".").lower() in _MONTH_WORD)
                for v in row
            )
        ):
            continue
        spec = _t12_header(row)
        if not spec or spec[0] != "t12_wide" or len(spec[1]) != 12:
            continue
        pairs = spec[1]
        if any((y is not None for _, (y, _) in pairs)):
            continue
        year_row = rows[i + 1]
        columns = {j for j, _ in pairs}
        if any((_text(v) for j, v in enumerate(year_row) if j not in columns)):
            continue
        years = [_text(_get(year_row, j)).removesuffix(".0") for j, _ in pairs]
        if not any((re.fullmatch("(?:19|20)\\d{2}", y) for y in years)):
            continue
        if not all((re.fullmatch("(?:19|20)\\d{2}", y) for y in years)):
            raise SheetError("Check the year below each T12 month. Some are missing or unreadable.")
        dated = [(j, (int(y), m)) for y, (j, (_, m)) in zip(years, pairs)]
        _chronological(dated)
        rows[i] = list(row)
        for j, (year, month) in dated:
            rows[i][j] = date(year, month, 1)
        rows[i + 1] = []
        split.append(i)
    if not split:
        return None
    if len(split) == 1:
        return "split_year"

    def caption(idx):
        values = [_norm(x) for x in rows[idx] if _text(x)]
        return values[0] if len(values) == 1 else ""

    def section(idx):
        titles = [
            (n, caption(n)) for n in range(max(0, idx - 5), idx) if any((_text(c) for c in rows[n]))
        ]
        if len(titles) < 3:
            return None
        (start, title), (_, name), (_, period) = titles[-3:]
        kind = re.match("^(income|expenses?)\\b", title)
        if (
            not kind
            or not name
            or (not re.match("^12\\s+month\\s+statement\\b", period))
            or any((not caption(n) for n, _ in titles[-3:]))
        ):
            return None
        return (start, kind[1].rstrip("s"), name)

    if len(split) == 2 and rows[split[0]] == rows[split[1]]:
        first, second = [section(i) for i in split]
        if (
            first
            and second
            and (first[1] == "income")
            and (second[1] == "expense")
            and (first[2] == second[2])
            and (second[0] > split[0] + 2)
        ):
            for n in range(second[0], split[1] + 1):
                rows[n] = []
            return "split_year_sections"
    raise SheetError(
        "More than one statement found. Separate the properties or periods before importing."
    )


def _candidate(rows, kind):
    found = []
    for i, row in enumerate(rows[:180]):
        if not row:
            continue
        headers = [_norm(c) for c in row]
        if kind == "t12":
            match = _t12_header(row)
            if match:
                found.append((i, headers, *match))
        else:
            keys = _rr_header(headers)
            if i + 1 < len(rows) and any((_RR.get(h) == "unit_id" for h in headers)):
                combined = [
                    " ".join(filter(None, (_norm(a), _norm(b))))
                    for a, b in zip_longest(row, rows[i + 1])
                ]
                combined_keys = _rr_header(combined)
                if combined_keys and (
                    not keys or sum((bool(v) for v in combined_keys)) > sum((bool(v) for v in keys))
                ):
                    found.append((i, combined, "rent_roll", (i + 2, combined_keys)))
                    continue
            if keys:
                found.append((i, headers, "rent_roll", (i + 1, keys)))
    if len(found) > 1:
        raise SheetError(
            "Multiple table headers found. Export just one statement or one rent roll per file."
        )
    return found[0] if found else None


def _write(rows):
    out = BytesIO()
    book = Workbook(write_only=True)
    sheet = book.create_sheet("Data")
    for raw in rows:
        clean = []
        for value in raw:
            if isinstance(value, str):
                cell = WriteOnlyCell(sheet, value=re.sub("[\\r\\n\\t]+", " ", value))
                cell.data_type = "s"
                clean.append(cell)
            else:
                clean.append(value)
        sheet.append(clean)
    book.save(out)
    book.close()
    return out.getvalue()


def prepare_local_sheet(file_bytes, filename, document_type):
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in {"csv", "tsv", "xls", "xlsx", "xlsm"}:
        raise SheetError("Choose .xlsx, .xls, .xlsm, .csv or .tsv.")
    if len(file_bytes) > 48 * 1024**2:
        raise SheetError("Use a file smaller than 48 MB. Export just the financial table.")
    try:
        match = None
        sheets = 0
        summary_only = False
        for title, rows, formulas in _sheets(file_bytes, ext):
            sheets += 1
            style = _split_dates(rows) if document_type == "t12" else None
            candidate = _candidate(rows, document_type)
            if not candidate and document_type == "t12":
                summary_only |= any(
                    (
                        {"period to date", "year to date"} <= {_norm(v) for v in row}
                        for row in rows[:60]
                    )
                )
            if candidate:
                if match and document_type == "rent_roll":
                    source_status = "name" not in [
                        h for h, k in zip(match[3][1], match[3][3][1]) if k == "status"
                    ]
                    has_status = "name" not in [
                        h for h, k in zip(candidate[1], candidate[3][1]) if k == "status"
                    ]
                    if source_status and (not has_status):
                        continue
                    if has_status and (not source_status):
                        match = None
                if match:
                    raise SheetError(
                        f"Both {match[0]!r} and {title!r} contain matching tables. Export only the intended sheet."
                    )
                match = (title, rows, formulas, candidate, style)
        if not match:
            if document_type == "rent_roll":
                raise SheetError(
                    "No rent roll found. Put Unit, Status and Market Rent in one header row. Include Floor Plan and SF for plan matching."
                )
            if summary_only:
                raise SheetError(
                    "This statement shows period and year-to-date totals. Export the underlying 12 monthly columns to create a T12. Summary balances cannot determine individual months."
                )
            raise SheetError(
                "No T12 found. Include a description and 12 consecutive month columns, or one row per description, month and amount."
            )
        title, rows, formulas, (idx, headers, family, detail), style = match
        layout = dict(
            family=family, headers=headers, sheet=title, header_row=idx + 1, container=ext
        )
        formatter = {"t12_wide": _wide, "rent_roll": _rr}.get(family)
        if formatter:
            output = formatter(rows, idx, layout, formulas, detail)
        else:
            output = _long(rows, idx, layout, formulas)
        notices = layout.pop("notices", [])
        if style:
            layout["family"] += "_" + style
            notices.append("Matched monthly headings to the year row below them.")
            if style == "split_year_sections":
                notices.append(
                    "Combined income and expense sections with matching property and period headers."
                )
        if sheets > 1:
            notices.append(f"Read the table on sheet {title!r} at row {idx + 1}.")
        warning = "\n".join(notices) or None
        return PreparedSheet(_write(output), Path(filename).stem + ".xlsx", layout, warning)
    except SheetError:
        raise
    except Exception as exc:
        raise SheetError(
            "Could not read this spreadsheet. Check its format, delimiters and saved values, then try again."
        ) from exc
