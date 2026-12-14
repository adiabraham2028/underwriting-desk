from collections import defaultdict
from decimal import Decimal
import re

_FIELD_LABELS = {
    "year_built": "year (?:built|constructed)|built in|vintage",
    "total_units": "total (?:apartment )?(?:units|apartments)|number of units|unit count|no\\.? of units|units",
    "total_sf": "total (?:rentable |net )?(?:area|square feet|sf)|net rentable (?:area|sf)",
    "avg_unit_sf": "(?:avg\\.?|average) unit (?:size|sf)",
    "current_occupancy": "(?:(?:current|physical|in.place) )?occupancy(?: rate)?",
    "asking_price": "asking price|list price|offering price|purchase price|price guidance",
    "price_per_unit": "price (?:per|/) (?:door|unit)|price/unit",
    "price_per_sf": "price (?:per|/) (?:sf|sq\\.? ft\\.?)|price/sf",
    "current_noi": "(?:(?:current|in.place|trailing|actual|t.?12) )?(?:noi|net operating income)",
    "current_egi": "(?:(?:current|actual|in.place) )?(?:egi|effective gross income)",
    "current_expenses": "(?:total |current |in.place )?operating expenses",
    "proforma_noi": "(?:pro.?forma|stabilized|projected) (?:noi|net operating income)",
    "cap_rate_in_place": "(?:(?:current|in.place|going.in|actual) )?cap(?:italization)? rate",
    "cap_rate_proforma": "(?:pro.?forma|stabilized|projected) cap(?:italization)? rate",
}
_PATTERNS = {
    key: re.compile(
        "\\b(?:"
        + label
        + ")\\b[\\s:#|=/–—.]{0,12}((?:[-−(]\\s*)?\\$?\\s*(?:[-−]\\s*)?)(\\d[\\d,]*(?:\\.\\d+)?)\\s*(million|mm|m\\b|k\\b|%|percent)?",
        re.I,
    )
    for key, label in _FIELD_LABELS.items()
}


def extract_facts(text):
    candidates = defaultdict(dict)
    sources, flags = ({}, [])
    for page, content in enumerate(text.split("\x0c"), 1):
        lines = [" ".join(line.strip().split()) for line in content.splitlines() if line.strip()]
        for idx, raw in enumerate(lines):
            line = raw
            if (
                idx + 1 < len(lines)
                and re.match("^\\$?\\s*[\\d,]", lines[idx + 1])
                and (not re.search("\\d$", raw))
            ):
                line += " " + lines[idx + 1]

            def record(key, val):
                candidates[key].setdefault(val, {"page": page, "quote": line[:300]})

            for key, pattern in _PATTERNS.items():
                for match in pattern.finditer(line):
                    prefix = line[max(0, match.start() - 22) : match.start()].lower()
                    if re.search(
                        "(pro.?forma|stabilized|projected|year (?:one|1)|economic)\\s*$", prefix
                    ) and key.startswith(("current_", "cap_rate_in_place")):
                        continue
                    if key == "total_units" and re.search(
                        "(vacant|occupied|available|model|affordable|leased)\\s*$", prefix
                    ):
                        continue
                    num = Decimal(match[2].replace(",", ""))
                    unit = (match[3] or "").lower()
                    if "(" in match[1] and (not line[match.end() :].lstrip().startswith(")")):
                        continue
                    if re.search("[-−(]", match[1]):
                        num = -num
                    if abs(num) > 10**13:
                        continue
                    if key in {"current_occupancy", "cap_rate_in_place", "cap_rate_proforma"}:
                        if unit in ("%", "percent") or num > 1:
                            num /= 100
                        if num > 1:
                            continue
                    elif unit in {"%", "percent"}:
                        continue
                    elif unit:
                        num *= 1000 if unit == "k" else 1000000
                    if key == "total_units" and (not (0 < num <= 100000 and num == int(num))):
                        continue
                    if key == "year_built" and (not 1700 <= num <= 2100):
                        continue
                    if key == "asking_price" and num < 1000:
                        continue
                    record(key, int(num) if int(num) == num else float(num))
            for key, label in [
                ("property_name", "property name|community name"),
                ("address", "property address|street address|address"),
            ]:
                value = re.search("^(?:" + label + ")\\s*[:|–-]\\s*([^|]{2,135})", raw, re.I)
                if value:
                    record(key, value[1].strip())
            location = re.search(
                "(?:^|,\\s*)([A-Za-z .'-]{2,60}),\\s*([A-Z]{2})\\s+(\\d{5})(?:-\\d{4})?\\b", raw
            )
            if location and page <= 3 and (not re.search("broker|advisors?|office", raw, re.I)):
                record("city", location[1].strip())
                record("state", location[2])
                record("zip_code", location[3])
            for m in re.finditer(
                "\\b(\\d{1,5})[- ]unit (?:multifamily|apartment|residential|community|property|complex|asset)\\b",
                raw,
                re.I,
            ):
                record("total_units", int(m[1]))
    result = {"_model_used": "local_evidence", "_sources": sources, "flags": flags}
    for key, options in candidates.items():
        if len(options) == 1:
            result[key], sources[key] = next(iter(options.items()))
        else:
            flags.append(
                {
                    "field": key,
                    "issue": f"Multiple values for {key.replace('_', ' ')} on pages "
                    + ", ".join((str(s["page"]) for s in list(options.values())[:5]))
                    + ". Check the original.",
                    "severity": "warning",
                }
            )
    return result


async def pdf_roll(text):
    from services.rent_roll_structural import _detect_header, _walk_units, build_summary

    rows = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if re.search("\\||\\t| {2,}", stripped):
            row = re.split("\\s*\\|\\s*|\\t| {2,}", stripped)
        else:
            compact = re.sub(
                "\\b(unit (?:number|type|#)|market rent|current rent|base rent|lease rent|sq ft|floor plan|move in)\\b",
                lambda m: m[0].replace(" ", "_"),
                stripped,
                flags=re.I,
            )
            row = [col.replace("_", " ") for col in compact.split()]
        if rows and row in rows[:6] and any(("unit" in str(col).lower() for col in row)):
            continue
        rows.append(row)
    try:
        _, mapping, start = _detect_header(rows)
        units = _walk_units(rows, start, mapping)
        if not units:
            raise ValueError("Empty roll")
        return build_summary(units, rows)
    except (ValueError, IndexError, KeyError) as exc:
        raise ValueError(
            "The PDF columns could not be reconciled. Use the Excel rent roll for this property."
        ) from exc
