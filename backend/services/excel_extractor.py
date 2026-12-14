import openpyxl
import io
import logging

logger = logging.getLogger(__name__)
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGIC = b"PK"


class UnreadableWorkbookError(Exception):

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def detect_workbook_format(file_bytes: bytes) -> str:
    if file_bytes[:8] == OLE_MAGIC:
        return "xls"
    if file_bytes[:2] == _ZIP_MAGIC:
        return "xlsx"
    return "unknown"


def _rows_openpyxl_with_map(file_bytes: bytes) -> tuple[list[str], list[int | None]]:
    try:
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    except Exception as e:
        raise UnreadableWorkbookError(
            "Could not read this file as an .xlsx workbook. It may be corrupt or not actually an Excel file."
        ) from e
    texts: list[str] = []
    row_numbers: list[int | None] = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        texts.append(f"=== Sheet: {sheet_name} ===")
        row_numbers.append(None)
        for row in ws.iter_rows():
            row_values = ["" if c.value is None else str(c.value) for c in row]
            if any((v for v in row_values)):
                texts.append("\t".join(row_values))
                row_numbers.append(row[0].row if row else None)
    return (texts, row_numbers)


def _rows_xlrd_with_map(file_bytes: bytes) -> tuple[list[str], list[int | None]]:
    import xlrd

    try:
        bk = xlrd.open_workbook(file_contents=file_bytes)
    except Exception as e:
        raise UnreadableWorkbookError(
            "Could not read this file as a legacy .xls (Excel 97-2003 / BIFF) workbook. It may be corrupt, truncated, or not actually a legacy Excel file."
        ) from e
    texts: list[str] = []
    row_numbers: list[int | None] = []
    for sheet in bk.sheets():
        texts.append(f"=== Sheet: {sheet.name} ===")
        row_numbers.append(None)
        for i in range(sheet.nrows):
            row_values = ["" if v in (None, "") else str(v) for v in sheet.row_values(i)]
            if any((v for v in row_values)):
                texts.append("\t".join(row_values))
                row_numbers.append(i + 1)
    return (texts, row_numbers)


def extract_excel_text(file_bytes: bytes) -> str:
    text, _ = extract_excel_text_with_row_map(file_bytes)
    return text


def extract_excel_text_with_row_map(file_bytes: bytes) -> tuple[str, list[int | None]]:
    kind = detect_workbook_format(file_bytes)
    try:
        if kind == "xlsx":
            texts, row_numbers = _rows_openpyxl_with_map(file_bytes)
        elif kind == "xls":
            texts, row_numbers = _rows_xlrd_with_map(file_bytes)
        else:
            raise UnreadableWorkbookError(
                "This file could not be read as an Excel workbook. It is neither a recognisable .xlsx (zipped OOXML) nor a legacy .xls (BIFF/OLE2) file — it may be empty, corrupt, or not a spreadsheet at all."
            )
    except UnreadableWorkbookError as e:
        logger.error(f"Error extracting Excel text: {e.reason}")
        raise
    return ("\n".join(texts), row_numbers)


def get_excel_structure(file_bytes: bytes) -> dict:
    try:
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        structure = {}
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            cells = {}
            for row in ws.iter_rows(min_row=1, max_row=50):
                for cell in row:
                    if cell.value is not None:
                        cells[cell.coordinate] = {
                            "value": str(cell.value),
                            "row": cell.row,
                            "column": cell.column_letter,
                        }
            structure[sheet_name] = {
                "cells": cells,
                "max_row": ws.max_row,
                "max_col": ws.max_column,
            }
        return structure
    except Exception as e:
        logger.error(f"Error getting Excel structure: {e}")
        raise


def extract_excel_rows(file_bytes: bytes, sheet_index: int = 0) -> list[dict]:
    try:
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        ws = wb.worksheets[sheet_index] if sheet_index < len(wb.worksheets) else wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        headers = [str(h).strip() if h is not None else f"col_{i}" for i, h in enumerate(rows[0])]
        result = []
        for row in rows[1:]:
            if not any((v is not None for v in row)):
                continue
            result.append({headers[i]: row[i] for i in range(min(len(headers), len(row)))})
        return result
    except Exception as e:
        logger.error(f"Error extracting Excel rows: {e}")
        return []
