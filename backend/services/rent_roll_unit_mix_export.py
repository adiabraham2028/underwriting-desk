from __future__ import annotations
from collections import OrderedDict
from datetime import date, timedelta

RR_COLUMNS = [
    "Unit",
    "Unit Type",
    "SF",
    "Resident",
    "Name",
    "Market Rent",
    "Charge Code",
    "Amount",
    "Res. Deposit",
    "Other Dep.",
    "Move In",
    "Lease Exp.",
]
MIX_COLUMNS = [
    "UnitType",
    "Desc1",
    "Avg. Rent",
    "SF",
    "Count",
    "Recent",
    "Current Mkt",
    "# of Recent",
]
_RENT_CHARGE_CODES = {"RENT", "BASE RENT"}
_FULL_TERM_DAYS = 360
_RECENT_WINDOW_DAYS = 90


def _rent_amount_and_code(unit: dict) -> tuple[float | None, str | None]:
    charges = unit.get("charges") or {}
    for code, amt in charges.items():
        if str(code).strip().upper() in _RENT_CHARGE_CODES:
            return (amt, str(code).strip())
    if not charges:
        base_rent = unit.get("base_rent")
        if base_rent is not None:
            return (base_rent, "RENT")
    return (None, None)


def _as_date(v) -> date | None:
    if v is None:
        return None
    if isinstance(v, date):
        return v
    s = str(v).strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def _is_full_term(move_in: date | None, lease_exp: date | None) -> bool:
    if move_in is None or lease_exp is None:
        return False
    return (lease_exp - move_in).days >= _FULL_TERM_DAYS


def build_rent_roll_export_blocks(extraction: dict, desc1_mapping: dict | None = None):
    if desc1_mapping:
        from services.rent_roll_desc1 import parse_desc1

        for _code, _label in desc1_mapping.items():
            parse_desc1(_label)
    desc1_mapping = desc1_mapping or {}
    units = extraction.get("unit_mix") or []
    as_of = _as_date(extraction.get("as_of_date"))
    window_start = as_of - timedelta(days=_RECENT_WINDOW_DAYS) if as_of else None
    rr_rows: list[dict] = []
    by_type: "OrderedDict[str, list[dict]]" = OrderedDict()
    for u in units:
        amount, charge_code = _rent_amount_and_code(u)
        is_vacant = u.get("status") in ("vacant", "model")
        move_in = u.get("move_in")
        lease_exp = u.get("lease_expiration")
        rr_amount = None if is_vacant else amount
        rr_charge_code = None if is_vacant else charge_code
        row = OrderedDict()
        row["Unit"] = u.get("unit_number")
        row["Unit Type"] = u.get("unit_type")
        row["SF"] = u.get("sf")
        row["Resident"] = u.get("resident_id")
        row["Name"] = u.get("resident_name")
        row["Market Rent"] = u.get("market_rent")
        row["Charge Code"] = rr_charge_code
        row["Amount"] = rr_amount
        row["Res. Deposit"] = u.get("resident_deposit")
        row["Other Dep."] = u.get("other_deposit")
        row["Move In"] = move_in
        row["Lease Exp."] = lease_exp
        rr_rows.append(dict(row))
        t = u.get("unit_type")
        by_type.setdefault(t, []).append(
            {
                "sf": u.get("sf"),
                "mkt": u.get("market_rent"),
                "amount": amount,
                "vacant": is_vacant,
                "move_in": _as_date(move_in),
                "lease_exp": _as_date(lease_exp),
            }
        )
    mix_rows: list[dict] = []
    for t, recs in by_type.items():
        sfs = [r["sf"] for r in recs if r["sf"] is not None]
        mkts = [r["mkt"] for r in recs if r["mkt"] is not None]
        amts = [r["amount"] for r in recs if r["amount"] is not None and (not r["vacant"])]
        recent_amts = []
        for r in recs:
            if window_start is None:
                continue
            if r["vacant"]:
                continue
            if r["amount"] is None:
                continue
            if r["move_in"] is None or r["move_in"] < window_start:
                continue
            if not _is_full_term(r["move_in"], r["lease_exp"]):
                continue
            recent_amts.append(r["amount"])
        row = OrderedDict()
        row["UnitType"] = t
        row["Desc1"] = desc1_mapping.get(t)
        row["Avg. Rent"] = sum(amts) / len(amts) if amts else None
        row["SF"] = sum(sfs) / len(sfs) if sfs else None
        row["Count"] = len(recs)
        row["Recent"] = sum(recent_amts) / len(recent_amts) if recent_amts else None
        row["Current Mkt"] = sum(mkts) / len(mkts) if mkts else None
        row["# of Recent"] = len(recent_amts)
        mix_rows.append(dict(row))
    return ({"columns": RR_COLUMNS, "rows": rr_rows}, {"columns": MIX_COLUMNS, "rows": mix_rows})
