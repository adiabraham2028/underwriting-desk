import re
import logging
from io import BytesIO
from services.rent_roll_structural import RentRollStructureError, parse_excel_rent_roll_structural

logger = logging.getLogger(__name__)
CLAUDE_RR_SYSTEM = "You are a real estate analyst parsing a rent roll. Extract all unit data. Return ONLY valid JSON matching the schema exactly. Use null for missing values."
CLAUDE_RR_SCHEMA = '\n{\n  "unit_mix": [\n    {\n      "unit_number": "string",\n      "unit_type": "raw code from document or bed/bath label",\n      "beds": 1.0,\n      "baths": 1.0,\n      "sf": 742.0,\n      "base_rent": 1615.0,\n      "market_rent": 1703.0,\n      "move_in": "YYYY-MM-DD or null",\n      "lease_expiration": "YYYY-MM-DD or null",\n      "status": "occupied|vacant|notice|model",\n      "charges": {\n        "RENT": 1615.0,\n        "GARAGE": 150.0\n      }\n    }\n  ]\n}\n\nRules:\n- One dict per unit (not per charge row)\n- beds/baths: parse from unit type code or column headers\n- status: normalize to occupied/vacant/notice/model\n- charges: all charge types found for this unit as a dict\n- base_rent: the RENT charge amount, not market rent\n- If the document shows individual charge rows per unit,\n  aggregate them into the charges dict for that unit\n'


def _is_pdf(filename: str, file_bytes: bytes) -> bool:
    return filename.lower().endswith(".pdf") or file_bytes[:4] == b"%PDF"


def _is_desk_excel(file_bytes: bytes) -> bool:
    try:
        import openpyxl

        wb = openpyxl.load_workbook(BytesIO(file_bytes), data_only=True, read_only=True)
        ws = wb.active
        text_parts = []
        for row in ws.iter_rows(max_row=40, values_only=True):
            for cell in row:
                if cell is not None:
                    text_parts.append(str(cell))
        text = " ".join(text_parts)
        if re.search("G\\d+_\\d+[A-Z]+", text):
            return True
        if "Charge" in text and "Amount" in text:
            return True
        if "Market" in text and "Rent" in text and ("Move" in text or "Lease" in text):
            return True
        return False
    except Exception:
        return False


def _extract_pdf_text(file_bytes: bytes) -> str:
    text = ""
    try:
        import fitz

        doc = fitz.open(stream=file_bytes, filetype="pdf")
        for page in doc:
            text += page.get_text()
    except Exception as e:
        logger.warning(f"PyMuPDF extraction failed: {e}")
    if len(text.strip()) < 200:
        try:
            from pdf2image import convert_from_bytes
            import pytesseract

            images = convert_from_bytes(file_bytes, dpi=200)
            for img in images:
                text += pytesseract.image_to_string(img)
        except Exception as e:
            logger.warning(f"OCR fallback failed: {e}")
    return text


def _build_summary(unit_mix: list) -> dict:
    total = len(unit_mix)
    occupied = sum((1 for u in unit_mix if u.get("status") == "occupied"))
    rents = [u["base_rent"] for u in unit_mix if u.get("base_rent")]
    mkt = [u["market_rent"] for u in unit_mix if u.get("market_rent")]
    total_current_monthly_income = sum(rents)
    total_market_monthly_income = sum(mkt)
    return {
        "total_units": total,
        "occupied_units": occupied,
        "rentable_units": total,
        "occupancy_rate": occupied / total if total else 0,
        "occupancy_is_derived": True,
        "avg_current_rent": sum(rents) / len(rents) if rents else 0,
        "avg_market_rent": sum(mkt) / len(mkt) if mkt else 0,
        "total_current_monthly_income": total_current_monthly_income,
        "total_market_monthly_income": total_market_monthly_income,
        "loss_to_lease": (
            total_market_monthly_income - total_current_monthly_income if rents and mkt else 0
        ),
        "as_of_date": None,
        "as_of_date_source": None,
        "rentable_units_warning": None,
        "unit_mix": unit_mix,
    }


def _content_mismatch_error(file_bytes: bytes, structural_error: Exception) -> dict | None:
    try:
        from services.document_type_detector import detect_document_type

        verdict = detect_document_type(file_bytes)
    except Exception:
        return None
    if verdict == "t12":
        return {
            "total_units": 0,
            "unit_mix": [],
            "error": "This file looks like a T12 financial statement, not a rent roll (type mismatch). It was not parsed as a rent roll.",
        }
    return None


async def parse_rent_roll_any_format(
    file_bytes: bytes, filename: str, llm_service=None, desk_parser_fn=None
) -> dict:
    if _is_pdf(filename, file_bytes):
        raw_text = _extract_pdf_text(file_bytes)
        content = f"Parse this PDF rent roll and extract all unit data.\n\n{raw_text[:5000]}\n\nReturn ONLY this JSON structure:\n{CLAUDE_RR_SCHEMA}\n"
        try:
            result = await llm_service.complete_json_with_retry(
                CLAUDE_RR_SYSTEM, content, max_tokens=4096
            )
            unit_mix = result.get("unit_mix", [])
            summary = _build_summary(unit_mix)
            logger.info(f"Rent roll: Claude PDF parse -> {summary.get('total_units', 0)} units")
            return summary
        except Exception as e:
            logger.error(f"Claude rent roll parse failed: {e}")
            return {"total_units": 0, "unit_mix": [], "error": str(e)}
    try:
        summary = parse_excel_rent_roll_structural(file_bytes)
        logger.info(f"Rent roll: structural parse -> {summary.get('total_units', 0)} units")
        return summary
    except RentRollStructureError as e:
        mismatch = _content_mismatch_error(file_bytes, e)
        if mismatch is not None:
            logger.warning(f"Rent roll: content/type mismatch — {mismatch['error']}")
            return mismatch
        logger.error(f"Rent roll structural parse refused: {e}")
        raise
