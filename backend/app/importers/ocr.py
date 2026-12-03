"""OCR through the Tesseract binary (a system dependency, never downloaded by the app)."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from app.importers.base import Cell, OcrUnavailable
from app.importers.common import ParseContext

_WINDOWS_DEFAULTS = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)


def find_tesseract(ctx: ParseContext | None = None) -> str | None:
    for candidate in (ctx.tesseract_cmd if ctx else None, os.environ.get("KPI_TESSERACT")):
        if candidate and Path(candidate).is_file():
            return candidate
    # Check bundled Tesseract placed beside the packaged executable or inside PyInstaller _MEIPASS
    exe_name = "tesseract.exe" if sys.platform == "win32" else "tesseract"
    for base in (Path(sys.executable).resolve().parent, Path(getattr(sys, "_MEIPASS", ""))):
        if str(base):
            bundled = base / "tesseract" / exe_name
            if bundled.is_file():
                return str(bundled)
    found = shutil.which("tesseract")
    if found:
        return found
    return next((p for p in _WINDOWS_DEFAULTS if Path(p).is_file()), None)


@dataclass
class OcrLine:
    words: list[tuple[int, int, str]]  # (left, right, text)
    top: int


@dataclass
class OcrPage:
    text: str
    lines: list[OcrLine]
    mean_confidence: float


def ocr_image(image, ctx: ParseContext) -> OcrPage:  # noqa: ANN001 - PIL.Image
    import pytesseract

    cmd = find_tesseract(ctx)
    if not cmd:
        raise OcrUnavailable(
            "OCR needs Tesseract, which was not found. Install it (Windows: UB Mannheim build; "
            "Linux: the tesseract-ocr package) or set KPI_TESSERACT to its path."
        )
    pytesseract.pytesseract.tesseract_cmd = cmd
    try:
        data = pytesseract.image_to_data(
            image, lang=ctx.ocr_language, output_type=pytesseract.Output.DICT,
            timeout=ctx.limits.ocr_seconds_per_page,
        )
    except RuntimeError as exc:  # pytesseract raises RuntimeError on timeout
        raise OcrUnavailable("OCR timed out on a page.") from exc
    except pytesseract.TesseractError as exc:
        raise OcrUnavailable(f"Tesseract failed: {str(exc)[:120]}") from exc

    by_line: dict[tuple[int, int, int], OcrLine] = {}
    confs: list[float] = []
    for i, word in enumerate(data["text"]):
        word = (word or "").strip()
        conf = float(data["conf"][i])
        if not word or conf < 0:
            continue
        confs.append(conf)
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        line = by_line.setdefault(key, OcrLine([], data["top"][i]))
        line.words.append((data["left"][i], data["left"][i] + data["width"][i], word))
    lines = sorted(by_line.values(), key=lambda ln: ln.top)
    text = "\n".join(" ".join(w[2] for w in ln.words) for ln in lines)
    return OcrPage(text, lines, sum(confs) / len(confs) if confs else 0.0)


def infer_table(page: OcrPage, gap_px: int = 60) -> list[list[Cell]] | None:
    """Rebuild a table from word positions: a gap wider than gap_px starts a new cell.

    Only returned when at least 3 consecutive lines share the same column count (>= 2).
    The result is a guess and is always reported as OCR_TABLE_INFERRED.
    """
    split: list[list[Cell]] = []
    for ln in page.lines:
        cells: list[str] = []
        prev_right: int | None = None
        for left, right, word in sorted(ln.words):
            if prev_right is not None and left - prev_right <= gap_px:
                cells[-1] += " " + word
            else:
                cells.append(word)
            prev_right = right
        split.append(list(cells))
    best: list[list[Cell]] = []
    run: list[list[Cell]] = []
    for row in split:
        if len(row) >= 2 and (not run or len(row) == len(run[0])):
            run.append(row)
        else:
            if len(run) > len(best):
                best = run
            run = [row] if len(row) >= 2 else []
    if len(run) > len(best):
        best = run
    return best if len(best) >= 3 else None
