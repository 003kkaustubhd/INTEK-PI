"""Standalone images (PNG/JPEG/TIFF): OCR only."""

from __future__ import annotations

from pathlib import Path

from app.importers.base import CorruptFile, ParseResult, UnsafeFile
from app.importers.common import ParseContext, add_table, build_table, clip_text
from app.importers.ocr import infer_table, ocr_image


class ImageParser:
    kind = "image"

    def parse(self, path: Path, ctx: ParseContext) -> ParseResult:
        from PIL import Image

        Image.MAX_IMAGE_PIXELS = ctx.limits.max_image_pixels
        result = ParseResult(kind=self.kind)
        try:
            with Image.open(path) as img:
                if img.width * img.height > ctx.limits.max_image_pixels:
                    raise UnsafeFile("The image is larger than the allowed pixel count.")
                result.metadata["size"] = [img.width, img.height]
                gray = img.convert("L")
        except (OSError, Image.DecompressionBombError) as exc:
            raise CorruptFile("The image could not be opened; it may be damaged.") from exc

        ocr = ocr_image(gray, ctx)  # raises OcrUnavailable with an install hint when Tesseract is missing
        result.warn("OCR_USED", "Text was recognised by OCR and may contain errors.")
        if ocr.mean_confidence < 60:
            result.warn("OCR_LOW_CONFIDENCE", f"OCR confidence is low ({ocr.mean_confidence:.0f}%).")
        result.text = clip_text(ocr.text, ctx, result)
        grid = infer_table(ocr)
        if grid:
            result.warn("OCR_TABLE_INFERRED", "A table was inferred from text positions. Check it.")
            add_table(result, build_table("Table 1 (OCR)", grid, ctx, result), ctx)
        return result
