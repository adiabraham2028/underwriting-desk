import os
import threading
import pypdfium2 as pdfium

_lock = threading.Lock()


def digital_first_page(data):
    with _lock, pdfium.PdfDocument(data) as pdf:
        return bool(len(pdf) and pdf[0].get_textpage().get_text_bounded().strip())


def read_pdf(data):
    pages = []
    ocr = None
    with _lock, pdfium.PdfDocument(data) as pdf:
        try:
            for page in pdf:
                text = page.get_textpage().get_text_bounded()
                if len(text.strip()) < 30:
                    import tesserocr

                    if ocr is None:
                        ocr = tesserocr.PyTessBaseAPI(
                            path=os.environ.get("DESK_TESSDATA", "./tessdata"), lang="eng"
                        )
                    scale = min(2.5, 2900 / max(1, *page.get_size()))
                    image = page.render(scale=scale).to_pil().convert("L")
                    ocr.SetImage(image)
                    text = ocr.GetUTF8Text().strip() or text
                    ocr.Clear()
                pages.append(text.replace("\r\n", "\n").strip())
                page.close()
        finally:
            if ocr is not None:
                ocr.End()
    if not any(pages):
        raise ValueError("No readable text was found. Supply a digital PDF or Excel workbook.")
    return "\x0c".join(pages)
