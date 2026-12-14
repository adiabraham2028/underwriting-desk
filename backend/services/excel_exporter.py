import io
import re
import json
import logging
import zipfile
import openpyxl
from openpyxl import load_workbook
from collections import defaultdict
from services.template_ooxml import Grid, Template

logger = logging.getLogger(__name__)


def get_template_unit_type_map(template_bytes: bytes) -> dict:
    try:
        wb = load_workbook(io.BytesIO(template_bytes), read_only=True)
    except Exception as e:
        logger.warning(f"get_template_unit_type_map: could not open template: {e}")
        return {}
    ws = None
    for name in wb.sheetnames:
        if re.sub("[\\s\\-_]", "", name).upper() == "RENTROLL":
            ws = wb[name]
            break
    if not ws:
        wb.close()
        return {}
    unit_types = {}
    for row in ws.iter_rows(min_row=7, max_row=30, min_col=1, max_col=2, values_only=True):
        code, desc = row
        if (
            code
            and desc
            and (str(code).strip().lower() not in ("unittype", "unit"))
            and (not str(code).startswith("="))
            and (not str(desc).startswith("="))
        ):
            unit_types[str(code)] = str(desc)
    wb.close()
    return unit_types


def parse_desk_beds_baths(unit_type: str) -> tuple:
    m = re.search("_(\\d)(\\d)[A-Z]", str(unit_type))
    if m:
        return (int(m.group(1)), int(m.group(2)))
    return (0, 0)


def map_desk_to_template_codes(unit_mix: list, template_unit_types: dict) -> dict:
    template_by_beds: dict = defaultdict(list)
    for code, desc in template_unit_types.items():
        m = re.search("(\\d+)\\s*BR\\s*/\\s*(\\d+)\\s*BA", str(desc), re.IGNORECASE)
        if m:
            key = (int(m.group(1)), int(m.group(2)))
            template_by_beds[key].append(code)
    mapping: dict = {}
    seen: set = set()
    for unit in unit_mix:
        ut = str(unit.get("unit_type", ""))
        if ut in seen:
            continue
        seen.add(ut)
        beds, baths = parse_desk_beds_baths(ut)
        candidates = template_by_beds.get((beds, baths), [])
        mapping[ut] = (
            candidates[0] if len(candidates) == 1 and ut not in template_unit_types else ut
        )
    return mapping


async def map_unit_types_with_claude(
    rent_roll_types: list, template_unit_types: dict, llm_service
) -> dict:
    system = "You are a real estate analyst. Map rent roll unit type codes to template codes by bed/bath/sf. Return ONLY valid JSON, no markdown."
    content = f'\nRent roll unit types:\n{json.dumps(rent_roll_types, indent=2)}\n\nAvailable template codes:\n{json.dumps(template_unit_types, indent=2)}\n\nMap each rent roll code to the single best matching template code.\nIf no close match exists, use the first template code with the same bed count.\n\nReturn ONLY:\n{{"mapping": {{"RENT_ROLL_CODE": "TEMPLATE_CODE"}}}}\n'
    result = await llm_service.complete_json_with_retry(system, content, max_tokens=512)
    return result.get("mapping", {})


MONTH_ORDER = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def literal_cell(ws, row, col, value):
    cell = ws.cell(row, col)
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"
    return cell


def statement_months(period_start, session_items):
    from datetime import date

    try:
        start = date.fromisoformat(str(period_start)[:10])
    except ValueError:
        start = None
    if not start:
        keys = next((list(i.monthly_values) for i in session_items if i.monthly_values), [])
        months = keys if len(keys) == 12 and set(keys) == set(MONTH_ORDER) else MONTH_ORDER
        return [(month, month, None) for month in months]
    months = []
    for i in range(12):
        year_delta, month = divmod(start.month - 1 + i, 12)
        dt = date(start.year + year_delta, month + 1, 1)
        abbr = MONTH_ORDER[month]
        months.append((abbr, f"{abbr}-{dt.year % 100:02d}", dt))
    return months


class _SheetAdapter:

    def __init__(self, ws):
        self.ws = ws

    def value(self, row, col):
        return self.ws.cell(row, col).value

    def formula(self, row, col):
        return self.ws.cell(row, col).data_type == "f"

    def write(self, row, col, value):
        if self.formula(row, col):
            raise ValueError("A formula occupies a required input cell.")
        literal_cell(self.ws, row, col, value)

    def prepare(self, header, start, width, count):
        r = header + 1
        while self.value(r, start) is not None and (not self.formula(r, start)):
            if r > header + count:
                for col in range(start, start + width):
                    if not self.formula(r, col):
                        self.write(r, col, None)
            r += 1

    def set_dimensions(self):
        pass


def _write_t12(ws, session_items, period_start=None):
    grid = ws if isinstance(ws, Grid) else _SheetAdapter(ws)
    location = next(
        (
            (r, c)
            for r in range(1, 51)
            for c in range(1, 17)
            if str(grid.value(r, c)).strip().upper() == "CATEGORY"
        ),
        None,
    )
    if not location:
        raise ValueError(
            "The T12 sheet needs a CATEGORY header followed by 12 months, Total and Assignment."
        )
    header, col = location
    if str(grid.value(header, col + 13)).strip().casefold() != "total" or str(
        grid.value(header, col + 14)
    ).strip().casefold() not in ("assignment", "classification"):
        raise ValueError(
            "Check the T12 layout. Expected CATEGORY, 12 months, Total and Assignment."
        )
    if not session_items or any(
        (not i.final_category or i.final_category == "SKIP" for i in session_items)
    ):
        raise ValueError("Assign a category to every T12 item before exporting the model.")
    table = grid.prepare(header, col, 15, len(session_items))
    months = statement_months(period_start, session_items)
    first = months[0][2]
    labels = [label for _, label, _ in months]
    date_row = next((r for r in (header, header - 1) if r > 0 and grid.formula(r, col + 2)), None)
    if date_row:
        if not first:
            raise ValueError(
                "The T12 has no reliable period start. Use a dated statement or the standalone T12 export."
            )
        grid.write(date_row, col + 1, first)
    if date_row != header:
        for offset, label in enumerate(labels, 1):
            grid.write(header, col + offset, label)
        if table is not None:
            grid.book.rename_columns(table, labels)
    period_row = (date_row or header) - 1
    if period_row > 0 and re.match(
        "^(?:statement )?period\\b", str(grid.value(period_row, col)), re.I
    ):
        grid.write(period_row, col, f"Period = {labels[0]} - {labels[-1]}")
    for row, item in enumerate(
        sorted(session_items, key=lambda i: i.display_order or 0), header + 1
    ):
        monthly = item.monthly_values or {}
        if set(monthly) - set(MONTH_ORDER):
            raise ValueError(
                "Unexpected month keys in this T12. Reprocess the source statement and retry."
            )
        values = [
            item.line_item_name,
            *(monthly.get(m, 0) for m, _, _ in months),
            item.trailing_total,
            item.final_category,
        ]
        for target, value in enumerate(values, col):
            grid.write(row, target, value)
    grid.set_dimensions()


def charges_for_export(unit):
    charges = unit.get("charges") or {}
    if charges:
        return list(charges.items())
    rent = unit.get("base_rent")
    vacant = str(unit.get("status") or "").casefold().startswith(("vacant", "model", "excluded"))
    if rent is not None and (not vacant or rent != 0):
        return [("RENT", rent)]
    return [(None, None)]


def _report_date(value):
    from datetime import date

    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return str(value)


def _unit_review(grid, units, confirmed):
    from collections import Counter
    from services.rent_roll_desc1 import suggest_desc1_labels

    active = grid.book.lookup_rows(grid.title)
    options = {}
    for row in range(8, 30):
        code, description = (grid.value(row, 1), grid.value(row, 2))
        if not code or not description or grid.formula(row, 1) or grid.formula(row, 2):
            continue
        if not active or row in active:
            options[str(code)] = str(description)
    counts = Counter((str(u.get("unit_type") or "") for u in units))
    suggestions = suggest_desc1_labels([{"unit_type": k} for k in counts])
    mapping, records, pending = ({}, [], {})
    for raw, count in counts.items():
        beds, baths = parse_desk_beds_baths(raw)
        label = confirmed.get(raw) or suggestions.get(raw)
        if not label and beds and baths:
            label = f"{beds} BR / {baths} BA"
        candidates = [k for k, desc in options.items() if desc == label]
        if raw in options and (not confirmed.get(raw) or options[raw] == label):
            mapping[raw] = raw
        elif len(candidates) == 1:
            mapping[raw] = candidates[0]
        else:
            pending[raw] = True
        records.append(
            (raw, count, label, mapping.get(raw), ", ".join(candidates) or "Check source")
        )
    if not pending:
        return (mapping, None, pending)
    review = grid.book.add_sheet("Unit type review", [25, 12, 30, 27, 68, 6, 25, 30], focus=True)
    review.write(1, 1, "Review unit types before using model totals")
    review.write(
        2,
        1,
        "Blank codes can leave units out of the Unit Mix formulas. Check the source and select a code in column D.",
    )
    review.write(
        3,
        1,
        "Choices update the matching Rent Roll rows in this workbook. Check occupancy, dates and template assumptions in Excel.",
    )
    review.write(
        4,
        1,
        "If no listed option fits, revise your template and export again. Additional charges appear separately from base rent.",
    )
    for col, heading in enumerate(
        (
            "Source type",
            "Units",
            "Floor plan hint",
            "Template code",
            "Candidates",
            None,
            "Available codes",
            "Description",
        ),
        1,
    ):
        review.write(6, col, heading)
        if heading:
            review.highlight(6, col, "header")
    for row, record in enumerate(records, 7):
        for col, value in enumerate(record, 1):
            review.write(row, col, value)
        review.highlight(row, 4, "input")
    for row, (code, description) in enumerate(options.items(), 7):
        review.write(row, 7, code)
        review.write(row, 8, description)
    if options:
        review.choices(f"D7:D{6 + len(records)}", f"$G$7:$G${6 + len(options)}")
    review.set_dimensions()
    return (mapping, review, {record[0]: i for i, record in enumerate(records, 7)})


def _write_rent_roll(ws, rr_data, unit_type_mapping, *, confirmed=None):
    grid = ws if isinstance(ws, Grid) else _SheetAdapter(ws)
    units = rr_data.get("unit_mix") or []
    structured = str(grid.value(30, 4)).strip().casefold() == "resident"
    if isinstance(grid, Grid):
        if grid.value(7, 1) == "Unit #" and grid.value(7, 5) == "Current Rent":
            from services.rent_roll_structural import _current_rent

            grid.prepare(7, 1, 9, len(units))
            for row, key in enumerate(("occupancy_rate", "avg_current_rent", "avg_market_rent"), 3):
                if not grid.formula(row, 2):
                    grid.write(row, 2, rr_data.get(key))
            for row, unit in enumerate(units, 8):
                data = [
                    unit.get("unit_number"),
                    unit.get("beds"),
                    unit.get("baths"),
                    unit.get("sf"),
                    _current_rent(unit),
                    unit.get("market_rent"),
                    _report_date(unit.get("move_in")),
                    _report_date(unit.get("lease_expiration")),
                    unit.get("status"),
                ]
                for c, value in enumerate(data, 1):
                    grid.write(row, c, value)
            grid.set_dimensions()
            return len(units)
        if str(grid.value(30, 1)).strip().casefold() != "unit":
            if not units:
                return 0
            raise ValueError(
                "Expected the Rent Roll charge table to start at A30. Use the starter workbook or a compatible template."
            )
        if str(grid.value(30, 8)).strip().casefold() != "amount":
            raise ValueError("Expected Amount at Rent Roll!H30.")
    if not grid.formula(3, 1):
        grid.write(3, 1, _report_date(rr_data.get("as_of_date")))
    review, links = (None, {})
    if isinstance(grid, Grid) and structured and units and ((7, 1) in grid.tables):
        unit_type_mapping, review, links = _unit_review(grid, units, confirmed or {})
    rows = []
    supplemental = []
    for unit in units:
        raw_type = str(unit.get("unit_type") or "")
        code = unit_type_mapping.get(raw_type) or raw_type
        status = str(unit.get("status") or "")
        charges = charges_for_export(unit)
        if structured:
            rent = next(
                ((k, v) for k, v in charges if str(k).strip().upper() in ("RENT", "BASE RENT")),
                (None, None),
            )
            vacant = status.casefold().startswith(("vacant", "model", "excluded"))
            if vacant:
                rent = (None, None)
            supplemental.extend(
                (
                    [unit.get("unit_number"), raw_type, k, v]
                    for k, v in charges
                    if (k, v) != rent and k is not None and (not vacant or v != 0)
                )
            )
            charges = [rent]
        for key, value in charges:
            resident = unit.get("resident_id")
            identity = (
                [resident, unit.get("resident_name") or status]
                if structured
                else [status, resident]
            )
            rows.append(
                [
                    unit.get("unit_number"),
                    code,
                    unit.get("sf"),
                    *identity,
                    unit.get("market_rent"),
                    key,
                    value,
                    unit.get("resident_deposit") if structured else None,
                    unit.get("other_deposit") if structured else None,
                    _report_date(unit.get("move_in")),
                    _report_date(unit.get("lease_expiration")),
                ]
            )
    grid.prepare(30, 1, 12, len(rows))
    for row, data in enumerate(rows, 31):
        for col, value in enumerate(data, 1):
            grid.write(row, col, value)
    if review:
        for index, unit in enumerate(units, 31):
            raw_type = str(unit.get("unit_type") or "")
            grid.link_code(index, 2, review, links[raw_type])
    grid.set_dimensions()
    if supplemental:
        if isinstance(grid, Grid):
            extra = grid.book.add_sheet("Additional charges", [20, 24, 34, 20])
        else:
            extra = _SheetAdapter(ws.parent.create_sheet("Additional charges"))
        for r, record in enumerate([["Unit", "Source type", "Charge", "Amount"], *supplemental], 1):
            for c, value in enumerate(record, 1):
                extra.write(r, c, value)
                if isinstance(extra, Grid) and (r == 1 or c == 4):
                    extra.highlight(r, c, "header" if r == 1 else "amount")
        extra.set_dimensions()
    return len(rows)


def _write_summary_fields(grid, rr_data, om_data):
    labels = {
        "property": om_data.get("property_name"),
        "property name": om_data.get("property_name"),
        "total units": rr_data.get("total_units"),
        "units in rent roll": rr_data.get("total_units"),
        "location": om_data.get("address"),
        "address": om_data.get("address"),
        "year built": om_data.get("year_built"),
        "asking price": om_data.get("asking_price"),
    }
    for row in range(1, 14):
        for col in (1, 11):
            label = str(grid.value(row, col)).strip().casefold()
            if label not in labels or grid.formula(row, col + 1):
                continue
            if labels[label] is not None or label in (
                "property",
                "property name",
                "units in rent roll",
            ):
                grid.write(row, col + 1, labels[label])
    grid.set_dimensions()


def export_populated_model(
    template_bytes: bytes,
    session_items: list,
    rent_roll_data: dict,
    om_data: dict,
    unit_type_mapping: dict = None,
    period_start: str = None,
    desc1_mapping: dict = None,
) -> bytes:
    book = Template(template_bytes)
    t12 = book.sheet("T12")
    if t12 is None:
        raise ValueError(
            "Template has no T12 sheet. Use the starter workbook or a compatible template."
        )
    _write_t12(t12, session_items, period_start)
    rent_roll = book.sheet("Rent Roll")
    if rent_roll:
        mapping = unit_type_mapping or {}
        if rent_roll_data.get("unit_mix"):
            codes = get_template_unit_type_map(template_bytes)
            if codes:
                mapped = map_desk_to_template_codes(rent_roll_data["unit_mix"], codes)
                mapped.update(
                    {
                        key: value
                        for key, value in mapping.items()
                        if isinstance(value, str) and value in codes
                    }
                )
                mapping = mapped
            else:
                mapping = {}
        _write_rent_roll(rent_roll, rent_roll_data, mapping, confirmed=desc1_mapping)
    elif rent_roll_data.get("unit_mix"):
        raise ValueError(
            "Template has no Rent Roll sheet. Use the starter workbook or a compatible template."
        )
    summary = book.sheet("Exec Summary", "Summary", "Executive Summary")
    if summary:
        _write_summary_fields(summary, rent_roll_data, om_data)
    return book.save()


def export_to_excel(template_bytes: bytes, luckysheet_json: dict, cell_mapping: dict) -> bytes:
    try:
        with zipfile.ZipFile(io.BytesIO(template_bytes)) as archive:
            macros = b"macroEnabled.main+xml" in archive.read("[Content_Types].xml")
        wb = load_workbook(io.BytesIO(template_bytes), keep_vba=macros)
    except Exception as e:
        logger.warning(f"Could not load template ({e}), creating new workbook")
        wb = openpyxl.Workbook()
    for sheet_data in luckysheet_json.get("sheets", []):
        sheet_name = sheet_data.get("name", "Sheet")
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.create_sheet(title=sheet_name)
        for entry in sheet_data.get("celldata", []):
            row = entry.get("r", 0) + 1
            col = entry.get("c", 0) + 1
            value = (entry.get("v") or {}).get("v")
            existing = ws.cell(row=row, column=col)
            if existing.value and str(existing.value).startswith("="):
                continue
            literal_cell(ws, row, col, value)
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return out.getvalue()


def create_default_template() -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    ws_s = wb.create_sheet("Summary")
    for cell, val in [
        ("A1", "PROPERTY SUMMARY"),
        ("A2", "Property Name"),
        ("A3", "Address"),
        ("A4", "City/State/Zip"),
        ("A6", "Total Units"),
        ("A7", "Total SF"),
        ("A8", "Year Built"),
        ("A10", "Asking Price"),
        ("A11", "Current Occupancy"),
        ("A12", "Current NOI"),
        ("A13", "Cap Rate (In-Place)"),
    ]:
        ws_s[cell] = val
    ws_rr = wb.create_sheet("Rent Roll")
    ws_rr["A1"] = "RENT ROLL SUMMARY"
    ws_rr["A3"] = "Occupancy Rate"
    ws_rr["A4"] = "Avg Current Rent"
    ws_rr["A5"] = "Avg Market Rent"
    for ci, h in enumerate(
        [
            "Unit #",
            "Beds",
            "Baths",
            "SF",
            "Current Rent",
            "Market Rent",
            "Lease Start",
            "Lease End",
            "Status",
        ],
        1,
    ):
        ws_rr.cell(row=7, column=ci, value=h)
    ws_t = wb.create_sheet("T-12")
    ws_t["A1"] = "TRAILING 12-MONTH OPERATING STATEMENT"
    for ci, h in enumerate(
        [
            "CATEGORY",
            "Jan",
            "Feb",
            "Mar",
            "Apr",
            "May",
            "Jun",
            "Jul",
            "Aug",
            "Sep",
            "Oct",
            "Nov",
            "Dec",
            "Total",
            "Assignment",
        ],
        1,
    ):
        ws_t.cell(row=7, column=ci, value=h)
    for sheet_name in ["Pro Forma", "Debt", "Returns", "Assumptions"]:
        wb.create_sheet(sheet_name)
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return out.getvalue()
