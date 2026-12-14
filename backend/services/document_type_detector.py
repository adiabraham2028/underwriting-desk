from __future__ import annotations
import io
import re
import openpyxl
from services.excel_extractor import detect_workbook_format

_MONTH_HDR = re.compile(
    "^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\\.?\\s*\\d{2,4}$", re.IGNORECASE
)
_DATE_HDR = re.compile("^\\d{1,2}[/-]\\d{1,2}[/-]\\d{2,4}$")
_BLDG_UNIT_SEP = "[-./\\s]*"
_UNIT_ID_HDR = re.compile(
    f"^(unit|unit\\s*#|unit\\s*no\\.?|unit\\s*number|bldg{_BLDG_UNIT_SEP}unit|building{_BLDG_UNIT_SEP}unit|unit{_BLDG_UNIT_SEP}bldg|unit{_BLDG_UNIT_SEP}building|unit\\s*type|apt\\.?|apartment)$",
    re.IGNORECASE,
)
_LEASE_DATE_HDR = re.compile(
    "^(move-?\\s*in|lease\\s*start|lease\\s*end|lease\\s*expir\\w*|move-?\\s*out)$", re.IGNORECASE
)
_SQFT_HDR = re.compile("^(sq\\.?\\s*ft\\.?|sqft|square\\s*feet|sf)$", re.IGNORECASE)
_T12_ROW_THRESHOLD = 8
_RENT_ROLL_GROUP_THRESHOLD = 2
_MAX_ROWS_SCANNED = 60
_MAX_SHEETS_SCANNED = 3


def _cell_str(value) -> str:
    return str(value).strip() if value is not None else ""


def _sheets_from_openpyxl(file_bytes: bytes) -> list[list[tuple]]:
    try:
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
    except Exception as e:
        raise ValueError(f"could not open file as an Excel workbook: {e}") from e
    return [
        list(wb[sheet_name].iter_rows(max_row=_MAX_ROWS_SCANNED, values_only=True))
        for sheet_name in wb.sheetnames[:_MAX_SHEETS_SCANNED]
    ]


def _sheets_from_xlrd(file_bytes: bytes) -> list[list[tuple]]:
    import xlrd

    try:
        bk = xlrd.open_workbook(file_contents=file_bytes)
    except Exception as e:
        raise ValueError("could not open file as a legacy .xls (BIFF) workbook") from e
    return [
        [sheet.row_values(i) for i in range(min(sheet.nrows, _MAX_ROWS_SCANNED))]
        for sheet in bk.sheets()[:_MAX_SHEETS_SCANNED]
    ]


def detect_document_type(file_bytes: bytes) -> str:
    kind = detect_workbook_format(file_bytes)
    if kind == "xlsx":
        sheets = _sheets_from_openpyxl(file_bytes)
    elif kind == "xls":
        sheets = _sheets_from_xlrd(file_bytes)
    else:
        raise ValueError(
            "could not open file as an Excel workbook: not a recognisable .xlsx (zipped OOXML) or legacy .xls (BIFF/OLE2) file"
        )
    t12_signal = False
    unit_group = False
    date_group = False
    sqft_group = False
    for rows in sheets:
        for row in rows:
            cells = [_cell_str(c) for c in row]
            month_like = sum(
                (1 for c in cells if c and (_MONTH_HDR.match(c) or _DATE_HDR.match(c)))
            )
            if month_like >= _T12_ROW_THRESHOLD:
                t12_signal = True
            if any((c and _UNIT_ID_HDR.match(c) for c in cells)):
                unit_group = True
            if any((c and _LEASE_DATE_HDR.match(c) for c in cells)):
                date_group = True
            if any((c and _SQFT_HDR.match(c) for c in cells)):
                sqft_group = True
    rent_roll_signal = sum([unit_group, date_group, sqft_group]) >= _RENT_ROLL_GROUP_THRESHOLD
    if t12_signal and (not rent_roll_signal):
        return "t12"
    if rent_roll_signal and (not t12_signal):
        return "rent_roll"
    return "unknown"
