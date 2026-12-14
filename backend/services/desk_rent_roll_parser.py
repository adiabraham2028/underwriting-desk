import math
from datetime import datetime, timedelta


def safe_float(value, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        f = float(value)
        return default if math.isnan(f) or math.isinf(f) else f
    except (ValueError, TypeError):
        return default


def _sanitize(obj):
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        return None
    return obj


def excel_serial_to_date(serial) -> str | None:
    if not serial or serial == 0:
        return None
    try:
        base = datetime(1899, 12, 30)
        delta = timedelta(days=int(float(serial)))
        return (base + delta).strftime("%Y-%m-%d")
    except Exception:
        return str(serial) if serial else None


def parse_desk_rent_roll_excel(file_bytes: bytes) -> dict:
    from services.rent_roll_structural import parse_excel_rent_roll_structural

    summary = parse_excel_rent_roll_structural(file_bytes)
    return _sanitize(summary)


def parse_desk_rent_roll(rows: list[dict]) -> list[dict]:
    units: dict[str, dict] = {}
    for row in rows:
        unit_num = str(row.get("Unit") or row.get("unit") or "").strip()
        if not unit_num:
            continue
        if unit_num not in units:
            units[unit_num] = {
                "unit_number": unit_num,
                "unit_type": row.get("Unit Type", ""),
                "sf": row.get("Unit\nSq Ft") or row.get("Unit Sq Ft") or row.get("sq_ft"),
                "resident_id": row.get("Resident", ""),
                "status_raw": row.get("Name", ""),
                "market_rent": row.get("Market\nRent") or row.get("Market Rent"),
                "move_in": excel_serial_to_date(row.get("Move In")),
                "lease_expiration": excel_serial_to_date(
                    row.get("Lease\nExpiration") or row.get("Lease Expiration")
                ),
                "move_out": excel_serial_to_date(row.get("Move Out")),
                "balance": safe_float(row.get("Balance")),
                "charges": {},
                "total_charges": 0.0,
            }
        charge_code = str(row.get("Charge\nCode") or row.get("Charge Code") or "").upper().strip()
        amount = safe_float(row.get("Amount"))
        if charge_code and amount:
            units[unit_num]["charges"][charge_code] = amount
            units[unit_num]["total_charges"] += amount
    result = []
    for u in units.values():
        charges = u["charges"]
        u["base_rent"] = charges.get("RENT") or charges.get("MABRENT") or 0
        u["garage_income"] = charges.get("GARAGE", 0)
        u["pet_rent"] = charges.get("PETRENT", 0) or charges.get("PET", 0)
        status_raw = str(u.get("status_raw", "")).upper()
        if "VACANT" in status_raw or not u["base_rent"]:
            u["status"] = "vacant"
        elif "NOTICE" in status_raw:
            u["status"] = "notice"
        elif "MODEL" in status_raw:
            u["status"] = "model"
        else:
            u["status"] = "occupied"
        result.append(u)
    return result
