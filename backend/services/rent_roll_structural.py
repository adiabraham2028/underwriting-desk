from __future__ import annotations
import io
import re
from collections import OrderedDict
from datetime import datetime, timedelta


class RentRollStructureError(ValueError):
    pass


UNIT_ID_ALIASES = {
    "unit",
    "bldg-unit",
    "bldg/unit",
    "bldg unit",
    "unit/bldg",
    "building/unit",
    "unit no",
    "unit no.",
    "unit #",
    "unit number",
}
STATUS_ALIASES = {"unit status", "unit/lease status", "status", "name"}
MARKET_RENT_ALIASES = {"market rent", "market + addl."}
ACTUAL_RENT_ALIASES = {"actual rent"}
CHARGE_CODE_ALIASES = {"charge code"}
AMOUNT_ALIASES = {"amount"}
SCHEDULED_CHARGES_ALIASES = {"scheduled charges"}
SQFT_ALIASES = {"sqft", "sq ft", "unit sq ft", "square feet", "sf"}
MOVE_IN_ALIASES = {"move-in", "move in", "move in date"}
MOVE_OUT_ALIASES = {"move-out", "move out"}
RESIDENT_ALIASES = {"resident", "resident id"}
UNIT_TYPE_ALIASES = {"unit type"}
LEASE_EXPIRATION_ALIASES = {"lease expiration", "lease exp", "lease exp."}
RESIDENT_DEPOSIT_ALIASES = {"resident deposit"}
OTHER_DEPOSIT_ALIASES = {"other deposit"}
_CONCEPT_ALIASES = {
    "unit_id": UNIT_ID_ALIASES,
    "status": STATUS_ALIASES,
    "market_rent": MARKET_RENT_ALIASES,
    "actual_rent": ACTUAL_RENT_ALIASES,
    "charge_code": CHARGE_CODE_ALIASES,
    "amount": AMOUNT_ALIASES,
    "scheduled_charges": SCHEDULED_CHARGES_ALIASES,
    "sqft": SQFT_ALIASES,
    "move_in": MOVE_IN_ALIASES,
    "move_out": MOVE_OUT_ALIASES,
    "lease_expiration": LEASE_EXPIRATION_ALIASES,
    "resident_id": RESIDENT_ALIASES,
    "unit_type": UNIT_TYPE_ALIASES,
    "resident_deposit": RESIDENT_DEPOSIT_ALIASES,
    "other_deposit": OTHER_DEPOSIT_ALIASES,
}
_REQUIRED_CONCEPTS = {"unit_id", "status", "market_rent"}
OCCUPIED_STATUSES = {
    "occupied",
    "occupied no notice",
    "notice rented",
    "notice unrented",
    "notice to vacate",
}
NOT_OCCUPIED_STATUSES = {
    "vacant",
    "model",
    "admin",
    "applicant",
    "vacant rented ready",
    "vacant rented not ready",
    "vacant unrented ready",
    "vacant unrented not ready",
    "excluded -model unit",
    "vacant-leased",
    "former resident",
    "former applicant",
    "pending renewal",
}
_ALL_RECOGNIZED_STATUSES = OCCUPIED_STATUSES | NOT_OCCUPIED_STATUSES
_NON_RENTABLE_PREFIX = "excluded -"


def _is_non_rentable_status(norm: str) -> bool:
    return norm.startswith(_NON_RENTABLE_PREFIX)


_EXCLUDED_CHARGE_CODES = {"", "-", "total", "charge code", "nan", "charge total:"}
_MAX_HEADER_SCAN_ROWS = 80


def _norm(s) -> str:
    if s is None:
        return ""
    return " ".join(str(s).strip().lower().split())


def _is_blank(v) -> bool:
    return v is None or (isinstance(v, str) and (not v.strip()))


def _to_float(v) -> float:
    if v is None:
        return 0.0
    if isinstance(v, str):
        s = v.strip().replace(",", "")
        if not s:
            return 0.0
        try:
            return float(s)
        except ValueError:
            return 0.0
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if f != f else f


def _to_float_or_none(row, col):
    if col is None or col >= len(row):
        return None
    v = row[col]
    if _is_blank(v):
        return None
    f = _to_float(v)
    return f


def _clean_str(row, col):
    if col is None or col >= len(row):
        return None
    v = row[col]
    if _is_blank(v):
        return None
    return str(v).strip()


def _excel_serial_to_date(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, str):
        s = v.strip()
        return s[:10] if s else None
    try:
        base = datetime(1899, 12, 30)
        return (base + timedelta(days=int(float(v)))).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OverflowError):
        return None


def _clean_date(row, col):
    if col is None or col >= len(row):
        return None
    return _excel_serial_to_date(row[col])


def _find_as_of_date(rows: list[list]) -> tuple[str | None, str | None]:
    for row in rows[:4]:
        for cell in row:
            if not isinstance(cell, str):
                continue
            text = cell.strip()
            if not text:
                continue
            if "as of" not in _norm(text):
                continue
            m = re.search("(\\d{1,2})/(\\d{1,2})/(\\d{4})", text)
            if not m:
                continue
            month, day, year = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
            try:
                dt = datetime(year, month, day)
            except ValueError:
                continue
            return (dt.strftime("%Y-%m-%d"), text)
    return (None, None)


def _combine(a, b) -> str | None:
    parts = [str(x).strip() for x in (a, b) if x is not None and str(x).strip()]
    return " ".join(parts) if parts else None


def _build_colmap(header_cells) -> dict[str, int]:
    colmap: dict[str, int] = {}
    for idx, cell in enumerate(header_cells):
        if cell is None:
            continue
        norm = _norm(cell)
        if not norm:
            continue
        for concept, aliases in _CONCEPT_ALIASES.items():
            if concept in colmap:
                continue
            if norm in aliases:
                colmap[concept] = idx
    return colmap


def _row_width(rows) -> int:
    return max((len(r) for r in rows), default=0)


def _pad(row, width) -> list:
    if len(row) >= width:
        return list(row)
    return list(row) + [None] * (width - len(row))


def _detect_header(rows: list[list]) -> tuple[int, dict, int]:
    width = _row_width(rows)
    limit = min(len(rows), _MAX_HEADER_SCAN_ROWS)
    for i in range(limit):
        row = _pad(rows[i], width)
        single = {_norm(c) for c in row if isinstance(c, str)}
        found = {concept for concept, aliases in _CONCEPT_ALIASES.items() if aliases & single}
        if _REQUIRED_CONCEPTS <= found:
            return (i, _build_colmap(row), i + 1)
        if i + 1 < len(rows):
            row2 = _pad(rows[i + 1], width)
            combined = [_combine(row[c], row2[c]) for c in range(width)]
            combined_norm = {_norm(c) for c in combined if c}
            found2 = {
                concept for concept, aliases in _CONCEPT_ALIASES.items() if aliases & combined_norm
            }
            if _REQUIRED_CONCEPTS <= found2:
                return (i, _build_colmap(combined), i + 2)
    raise RentRollStructureError(
        f"no confident header row found: no row in the first {limit} contains a unit-identifier column, a status column, and a market-rent column together"
    )


def _is_rollup_stop(row) -> bool:
    for v in row:
        if isinstance(v, str):
            s = v.strip()
            low = s.lower()
            if low.endswith("total:") and low != "charge total:":
                return True
            if _norm(s) == "summary groups":
                return True
    return False


def _norm_status(raw) -> str:
    s = _norm(raw)
    return re.sub("\\s-(?=\\S)", " - ", s)


def _classify_status(raw, name_as_status: bool = False) -> tuple[str, bool, bool]:
    norm = _norm_status(raw)
    non_rentable = _is_non_rentable_status(norm)
    if norm in OCCUPIED_STATUSES:
        return (norm, True, non_rentable)
    if norm in NOT_OCCUPIED_STATUSES:
        return (norm, False, non_rentable)
    if non_rentable:
        return (norm, False, True)
    if name_as_status:
        return ("occupied", True, False)
    raise RentRollStructureError(
        f"unrecognized unit status: {raw!r} — not in the corpus vocabulary. Refusing rather than defaulting into a bucket."
    )


_T_ID_RE = re.compile("^t\\d+$")


def _is_t_id(v) -> bool:
    return isinstance(v, str) and bool(_T_ID_RE.match(v.strip()))


def _status_column_holds_names(rows: list[list], data_start: int, colmap: dict) -> bool:
    status_col = colmap.get("status")
    res_col = colmap.get("resident_id")
    if status_col is None or res_col is None:
        return False
    width = _row_width(rows)
    unit_col = colmap["unit_id"]
    saw_out_of_vocab = False
    for raw_row in rows[data_start:]:
        row = _pad(raw_row, width)
        if _is_rollup_stop(row):
            break
        if unit_col >= len(row) or _is_blank(row[unit_col]):
            continue
        status_raw = row[status_col] if status_col < len(row) else None
        if _is_blank(status_raw):
            continue
        norm = _norm_status(status_raw)
        in_vocab = norm in _ALL_RECOGNIZED_STATUSES or _is_non_rentable_status(norm)
        has_t_id = _is_t_id(row[res_col]) if res_col < len(row) else False
        if in_vocab:
            if has_t_id:
                return False
        else:
            if not has_t_id:
                return False
            saw_out_of_vocab = True
    return saw_out_of_vocab


def _find_printed_rentable_units(rows: list[list]) -> int | None:
    width = _row_width(rows)
    for row in rows:
        row = _pad(row, width)
        for idx, cell in enumerate(row):
            if isinstance(cell, str) and _norm(cell) == "total rentable units":
                if idx + 1 < len(row) and isinstance(row[idx + 1], (int, float)):
                    return int(row[idx + 1])
    return None


def _add_charge(charges: dict, code: str, amount: float) -> None:
    if code not in charges:
        charges[code] = amount
        return
    n = 2
    while f"{code} ({n})" in charges:
        n += 1
    charges[f"{code} ({n})"] = amount


def _walk_units(rows: list[list], data_start: int, colmap: dict) -> "OrderedDict[str, dict]":
    width = _row_width(rows)
    unit_col = colmap["unit_id"]
    status_col = colmap.get("status")
    has_charge_code = "charge_code" in colmap
    code_col = colmap.get("charge_code")
    amt_col = colmap.get("amount", colmap.get("scheduled_charges"))
    sched_col = colmap.get("scheduled_charges")
    actual_col = colmap.get("actual_rent")
    name_as_status = _status_column_holds_names(rows, data_start, colmap)
    units: "OrderedDict[str, dict]" = OrderedDict()
    current: str | None = None
    seen_any_unit = False

    def _charge_from_row(row) -> tuple[str, float] | None:
        if not has_charge_code or code_col is None or code_col >= len(row):
            return None
        code_raw = row[code_col]
        if not isinstance(code_raw, str):
            return None
        code = code_raw.strip()
        if _norm(code) in _EXCLUDED_CHARGE_CODES:
            return None
        amt = _to_float(row[amt_col]) if amt_col is not None and amt_col < len(row) else 0.0
        return (code, amt)

    for raw_row in rows[data_start:]:
        row = _pad(raw_row, width)
        if _is_rollup_stop(row):
            break
        uid_raw = row[unit_col] if unit_col < len(row) else None
        if _is_blank(uid_raw):
            if current is None:
                if seen_any_unit:
                    continue
                pair = _charge_from_row(row)
                if pair is not None:
                    raise RentRollStructureError(
                        f"a continuation row (blank unit id) carrying a charge ({pair[0]!r}={pair[1]!r}) appeared before any unit row — malformed structure, not a continuation of nothing"
                    )
                continue
            pair = _charge_from_row(row)
            if pair is not None:
                _add_charge(units[current]["charges"], pair[0], pair[1])
            continue
        status_raw = row[status_col] if status_col is not None and status_col < len(row) else None
        if _is_blank(status_raw):
            current = None
            continue
        key = str(uid_raw).strip()
        status_norm, occupied, non_rentable = _classify_status(status_raw, name_as_status)
        is_new = key not in units
        seen_any_unit = True
        resident_name = str(status_raw).strip() if not _is_blank(status_raw) else None
        if is_new:
            units[key] = {
                "unit_number": key,
                "unit_type": _clean_str(row, colmap.get("unit_type")),
                "sf": _to_float_or_none(row, colmap.get("sqft")),
                "resident_id": _clean_str(row, colmap.get("resident_id")),
                "resident_name": resident_name,
                "status": status_norm,
                "_occupied": occupied,
                "_non_rentable": non_rentable,
                "market_rent": _to_float_or_none(row, colmap.get("market_rent")),
                "move_in": _clean_date(row, colmap.get("move_in")),
                "move_out": _clean_date(row, colmap.get("move_out")),
                "lease_expiration": _clean_date(row, colmap.get("lease_expiration")),
                "resident_deposit": _to_float_or_none(row, colmap.get("resident_deposit")),
                "other_deposit": _to_float_or_none(row, colmap.get("other_deposit")),
                "charges": {},
                "base_rent": None,
            }
        else:
            u = units[key]
            if u["market_rent"] is None:
                u["market_rent"] = _to_float_or_none(row, colmap.get("market_rent"))
            if u["sf"] is None:
                u["sf"] = _to_float_or_none(row, colmap.get("sqft"))
            if u["unit_type"] is None:
                u["unit_type"] = _clean_str(row, colmap.get("unit_type"))
            if u["resident_id"] is None:
                u["resident_id"] = _clean_str(row, colmap.get("resident_id"))
            if u["resident_name"] is None:
                u["resident_name"] = resident_name
            if u["move_in"] is None:
                u["move_in"] = _clean_date(row, colmap.get("move_in"))
            if u["move_out"] is None:
                u["move_out"] = _clean_date(row, colmap.get("move_out"))
            if u["lease_expiration"] is None:
                u["lease_expiration"] = _clean_date(row, colmap.get("lease_expiration"))
            if u["resident_deposit"] is None:
                u["resident_deposit"] = _to_float_or_none(row, colmap.get("resident_deposit"))
            if u["other_deposit"] is None:
                u["other_deposit"] = _to_float_or_none(row, colmap.get("other_deposit"))
        current = key
        if has_charge_code:
            pair = _charge_from_row(row)
            if pair is not None:
                _add_charge(units[key]["charges"], pair[0], pair[1])
        elif sched_col is not None:
            val = _to_float_or_none(row, sched_col)
            if val is not None and units[key]["base_rent"] is None:
                units[key]["base_rent"] = val
        elif actual_col is not None:
            val = _to_float_or_none(row, actual_col)
            if val is not None and units[key]["base_rent"] is None:
                units[key]["base_rent"] = val
    return units


_RENT_CHARGE_CODES = {"RENT", "BASE RENT"}


def _current_rent(unit: dict) -> float | None:
    charges = unit.get("charges") or {}
    for k, v in charges.items():
        if k.strip().upper() in _RENT_CHARGE_CODES:
            return v
    if not charges:
        return unit.get("base_rent")
    return None


def render_rentable_disagreement_summary(printed_rentable: int, derived_rentable: int) -> str:
    gap = abs(printed_rentable - derived_rentable)
    return f"This file's printed 'Total Rentable Units' ({printed_rentable}) disagrees with the count derived from its own unit rows ({derived_rentable} = total units minus units the file marks 'Excluded -'), a gap of {gap} unit{('s' if gap != 1 else '')}. The printed value ({printed_rentable}) is used for occupancy, as the vendor's own stated answer for its own document; the derived value ({derived_rentable}) is shown here so the disagreement can be checked against the file directly."


def build_summary(units: "OrderedDict[str, dict]", rows: list[list]) -> dict:
    total_units = len(units)
    occupied_units = sum((1 for u in units.values() if u["_occupied"]))
    non_rentable_units = sum((1 for u in units.values() if u.get("_non_rentable")))
    derived_rentable = total_units - non_rentable_units
    printed_rentable = _find_printed_rentable_units(rows)
    rentable_units_warning = None
    if printed_rentable is not None:
        occupancy_denominator = printed_rentable
        occupancy_is_derived = False
        rentable_units = printed_rentable
        if printed_rentable != derived_rentable:
            rentable_units_warning = render_rentable_disagreement_summary(
                printed_rentable, derived_rentable
            )
    else:
        occupancy_denominator = derived_rentable
        occupancy_is_derived = True
        rentable_units = derived_rentable
    occupancy_rate = occupied_units / occupancy_denominator if occupancy_denominator else 0.0
    market_rents = [u["market_rent"] for u in units.values() if u["market_rent"] is not None]
    avg_market_rent = sum(market_rents) / len(market_rents) if market_rents else 0.0
    current_rents = [cr for u in units.values() if (cr := _current_rent(u)) is not None]
    avg_current_rent = sum(current_rents) / len(current_rents) if current_rents else 0.0
    unit_mix = []
    for u in units.values():
        entry = dict(u)
        entry.pop("_occupied", None)
        entry.pop("_non_rentable", None)
        unit_mix.append(entry)
    total_current_monthly_income = sum(current_rents)
    total_market_monthly_income = sum(market_rents)
    loss_to_lease = (
        total_market_monthly_income - total_current_monthly_income
        if current_rents and market_rents
        else 0
    )
    as_of_date, as_of_date_source = _find_as_of_date(rows)
    return {
        "total_units": total_units,
        "occupied_units": occupied_units,
        "rentable_units": rentable_units,
        "occupancy_rate": occupancy_rate,
        "occupancy_is_derived": occupancy_is_derived,
        "avg_market_rent": avg_market_rent,
        "avg_current_rent": avg_current_rent,
        "total_current_monthly_income": total_current_monthly_income,
        "total_market_monthly_income": total_market_monthly_income,
        "loss_to_lease": loss_to_lease,
        "as_of_date": as_of_date,
        "as_of_date_source": as_of_date_source,
        "rentable_units_warning": rentable_units_warning,
        "unit_mix": unit_mix,
    }


def _rows_from_openpyxl(file_bytes: bytes) -> list[list]:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    ws = wb[wb.sheetnames[0]]
    width = ws.max_column
    return [list(row) for row in ws.iter_rows(max_col=width, values_only=True)]


def _rows_from_xlrd(file_bytes: bytes) -> list[list]:
    import xlrd

    bk = xlrd.open_workbook(file_contents=file_bytes)
    sh = bk.sheet_by_index(0)
    return [sh.row_values(i) for i in range(sh.nrows)]


def parse_excel_rent_roll_structural(file_bytes: bytes) -> dict:
    try:
        rows = _rows_from_openpyxl(file_bytes)
    except Exception:
        try:
            rows = _rows_from_xlrd(file_bytes)
        except Exception as e:
            raise RentRollStructureError(
                f"could not open file as Excel (xlsx or legacy xls): {e}"
            ) from e
    header_idx, colmap, data_start = _detect_header(rows)
    units = _walk_units(rows, data_start, colmap)
    return build_summary(units, rows)
