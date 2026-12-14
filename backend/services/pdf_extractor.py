import os
import io
import logging

logger = logging.getLogger(__name__)


def is_pdf(file_bytes: bytes) -> bool:
    return b"%PDF-" in file_bytes[:1024]


_looks_like_pdf = is_pdf


def _classify_pdf(file_bytes: bytes) -> str:
    try:
        if os.environ.get("LLM_PROVIDER") == "local":
            from services.offline_pdf import digital_first_page

            return "pdf_digital" if digital_first_page(file_bytes) else "pdf_scanned"
        import fitz

        doc = fitz.open(stream=file_bytes, filetype="pdf")
        if len(doc) == 0:
            return "pdf_digital"
        text = doc[0].get_text()
        doc.close()
        return "pdf_scanned" if len(text.strip()) < 100 else "pdf_digital"
    except Exception as e:
        logger.warning(f"Error detecting PDF format: {e}")
        return "pdf_digital"


def detect_format(file_bytes: bytes, filename: str) -> str:
    if _looks_like_pdf(file_bytes):
        return _classify_pdf(file_bytes)
    ext = filename.lower().split(".")[-1] if "." in filename else ""
    if os.environ.get("LLM_PROVIDER") == "local" and ext in ("tsv", "xlsm"):
        return "excel"
    if ext in ("xlsx", "xls", "csv"):
        return "excel"
    if ext == "docx":
        return "docx"
    if ext == "pdf":
        return _classify_pdf(file_bytes)
    return "pdf_digital"


def extract_pdf_text(file_bytes: bytes, file_format: str) -> str:
    if os.environ.get("LLM_PROVIDER") == "local":
        from services.offline_pdf import read_pdf

        return read_pdf(file_bytes)
    import fitz
    import pytesseract
    from PIL import Image

    doc = fitz.open(stream=file_bytes, filetype="pdf")
    texts = []
    for page_num in range(len(doc)):
        page = doc[page_num]
        if file_format == "pdf_digital":
            text = page.get_text()
            texts.append(text)
        else:
            mat = fitz.Matrix(2, 2)
            pix = page.get_pixmap(matrix=mat)
            img_bytes = pix.tobytes("png")
            img = Image.open(io.BytesIO(img_bytes))
            text = pytesseract.image_to_string(img)
            texts.append(text)
    doc.close()
    return "\n\n".join(texts)
