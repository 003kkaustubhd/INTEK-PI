"""PDF: text layer and ruled/aligned tables via pdfplumber; image-only pages go through OCR."""

from __future__ import annotations

from pathlib import Path

from app.importers.base import Cell, CorruptFile, OcrUnavailable, ParseResult, PasswordProtected
from app.importers.common import ParseContext, add_table, build_table, clip_text
from app.importers.ocr import find_tesseract, infer_table, ocr_image


def _render_page(path: Path, index: int, ctx: ParseContext):  # noqa: ANN202 - PIL.Image
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    try:
        page = pdf[index]
        w, h = page.get_size()
        scale = 200 / 72
        while w * scale * h * scale > ctx.limits.max_image_pixels:
            scale *= 0.8
        return page.render(scale=scale).to_pil().convert("L")
    finally:
        pdf.close()


class PdfParser:
    kind = "pdf"

    def parse(self, path: Path, ctx: ParseContext) -> ParseResult:
        import pdfplumber
        from pdfminer.pdfdocument import PDFPasswordIncorrect

        result = ParseResult(kind=self.kind)
        texts: list[str] = []
        ocr_pages = 0
        ocr_skipped: list[int] = []
        try:
            pdf = pdfplumber.open(str(path))
        except PDFPasswordIncorrect as exc:
            raise PasswordProtected("This PDF is password-protected. Remove the password and try again.") from exc
        except Exception as exc:
            if "password" in str(exc).lower() or "encrypt" in str(exc).lower():
                raise PasswordProtected("This PDF is encrypted. Remove the password and try again.") from exc
            raise CorruptFile("The PDF could not be opened; it may be damaged.") from exc

        with pdf:
            total_pages = len(pdf.pages)
            result.metadata["pages"] = total_pages
            if total_pages > ctx.limits.max_pdf_pages:
                result.warn("PAGES_LIMIT", f"Only the first {ctx.limits.max_pdf_pages} of {total_pages} pages were read.")
            for n, page in enumerate(pdf.pages[: ctx.limits.max_pdf_pages], start=1):
                loc = f"page {n}"
                try:
                    text = page.extract_text() or ""
                    tables = page.extract_tables()
                except Exception as exc:
                    result.warn("PAGE_UNREADABLE", f"Page {n} could not be read: {type(exc).__name__}.", loc)
                    continue
                for k, grid in enumerate(tables, start=1):
                    rows: list[list[Cell]] = [[(c.strip() or None) if isinstance(c, str) else c for c in r] for r in grid]
                    add_table(result, build_table(f"Page {n} table {k}", rows, ctx, result, location=loc), ctx)
                if text.strip():
                    texts.append(text)
                if text.strip() or tables:
                    continue
                if not page.images:
                    result.warn("EMPTY_PAGE", f"Page {n} has no text and no images.", loc)
                    continue
                # Image-only page: OCR it.
                if ocr_pages >= ctx.limits.max_ocr_pages:
                    ocr_skipped.append(n)
                    continue
                if not find_tesseract(ctx):
                    ocr_skipped.append(n)
                    result.metadata["ocr_unavailable"] = True
                    continue
                try:
                    ocr = ocr_image(_render_page(path, n - 1, ctx), ctx)
                except OcrUnavailable as exc:
                    result.warn("OCR_FAILED", exc.message, loc)
                    continue
                ocr_pages += 1
                result.warn("OCR_USED", f"Page {n} is an image; its text was recognised by OCR and may contain errors.", loc)
                if ocr.mean_confidence < 60:
                    result.warn("OCR_LOW_CONFIDENCE", f"OCR confidence on page {n} is low ({ocr.mean_confidence:.0f}%).", loc)
                if ocr.text:
                    texts.append(ocr.text)
                grid = infer_table(ocr)
                if grid:
                    result.warn("OCR_TABLE_INFERRED", f"A table on page {n} was inferred from text positions. Check it.", loc)
                    add_table(result, build_table(f"Page {n} table 1 (OCR)", grid, ctx, result, location=loc), ctx)

        if ocr_skipped:
            reason = "OCR (Tesseract) is not installed" if result.metadata.get("ocr_unavailable") else "the OCR page limit was reached"
            result.warn(
                "SCANNED_PAGES_SKIPPED",
                f"{len(ocr_skipped)} image-only page(s) were not read because {reason}: pages "
                + ", ".join(map(str, ocr_skipped[:20])) + ("..." if len(ocr_skipped) > 20 else "") + ".",
            )
        result.text = clip_text("\n\n".join(texts), ctx, result)
        return result
