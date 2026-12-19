"""Local PDF pre-flight complexity inspection (Smart Skip) and Tier-3 fallback parser.

Uses strictly permissive open-source libraries (zero AGPL, zero PyTorch):
- `pypdfium2` (BSD-3-Clause / Apache-2.0): fast page counting and page-to-PNG rendering
- `pdfplumber` (MIT): text extraction, font-size heading inference, table extraction, vector-drawing inspection
- `pypdf` (BSD-3-Clause): embedded raster image byte extraction
"""
from __future__ import annotations

import hashlib
import io
import logging
import re
import statistics
from collections import Counter
from typing import Any

from PIL import Image

logger = logging.getLogger(__name__)

from src.kc.modules.ingestion.parsers.local_formats import (
    MAX_FIGURE_ASPECT_RATIO,
    MIN_FIGURE_DIM_PX,
    _normalize_image_bytes,
)
from src.kc.modules.ingestion.parsers.models import (
    ParsedDocument,
    ParsedFigure,
    ParsedPage,
    ParsedTable,
    PdfComplexityReport,
    format_markdown_table,
    safe_text,
)

# Heuristics for Smart Skip classification
SCANNED_PAGE_MAX_CHARS = 60
MIN_RASTER_PT = 90.0
VECTOR_CURVE_DIAGRAM_THRESHOLD = 10
VECTOR_PRIMITIVE_DIAGRAM_THRESHOLD = 35
MULTI_COLUMN_MIN_WORDS = 45
PDF_RENDER_SCALE = 2  # ~144 DPI for vision LLM readability without oversized PNGs
LARGE_PDF_FAST_THRESHOLD = 40  # Switch to C-speed pypdfium2 text extraction at >= 40 pages
_PDFIUM_OBJ_PATH = 2
_PDFIUM_OBJ_IMAGE = 3
_HEADING_PREFIX_RE = re.compile(
    r"^(?:part|chapter|book|section|appendix|epilogue|prologue|preface|introduction)\b",
    re.IGNORECASE,
)


def _format_pdfium_page_markdown(raw_text: str) -> str:
    """Normalize pypdfium2 page text into clean Markdown paragraphs and obvious chapter headings."""
    cleaned = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        return ""
    blocks: list[str] = []
    para_lines: list[str] = []

    def _flush() -> None:
        nonlocal para_lines
        if para_lines:
            merged = " ".join(para_lines).strip()
            if merged:
                blocks.append(merged)
            para_lines = []

    for raw_line in cleaned.split("\n"):
        line = " ".join(raw_line.split()).strip()
        if not line:
            _flush()
            continue
        is_short_heading = (
            3 <= len(line) <= 90
            and not line.endswith((".", ",", ";", ":"))
            and (
                bool(_HEADING_PREFIX_RE.match(line))
                or (line.isupper() and sum(c.isalpha() for c in line) >= 3)
            )
        )
        if is_short_heading:
            _flush()
            blocks.append(f"## {line}")
            continue
        para_lines.append(line)
    _flush()
    return "\n\n".join(blocks)


def _inspect_and_parse_large_pdf_pdfium(
    data: bytes,
    filename: str,
    *,
    allow_smart_skip: bool = True,
    always_build_doc: bool = False,
    parser_tier: str = "local_smart_skip",
) -> tuple[PdfComplexityReport, ParsedDocument | None]:
    """C-speed `pypdfium2` inspection + text extraction for large PDFs (>= 40 pages).

    Avoids pure-Python `pdfplumber` taking 15-30+ minutes and hundreds of MB of RAM on
    book-length PDFs while still detecting scanned PDFs and diagram-heavy decks.
    """
    import pypdfium2

    scanned_pages: list[int] = []
    diagram_pages: list[int] = []
    raster_image_pages: list[int] = []
    rich_text_pages = 0
    page_texts: list[str] = []

    pdf = pypdfium2.PdfDocument(data)
    try:
        page_count = max(1, len(pdf))
        for page_no in range(1, page_count + 1):
            page = pdf[page_no - 1]
            try:
                tp = page.get_textpage()
                try:
                    raw_txt = tp.get_text_range() or ""
                finally:
                    tp.close()
                stripped = raw_txt.strip()
                char_count = len(stripped)
                if char_count >= 120:
                    rich_text_pages += 1

                img_count = 0
                path_count = 0
                try:
                    for _ in page.get_objects(filter=[_PDFIUM_OBJ_IMAGE]):
                        img_count += 1
                        if img_count >= 2:
                            break
                    for _ in page.get_objects(filter=[_PDFIUM_OBJ_PATH]):
                        path_count += 1
                        if path_count >= 80:
                            break
                except Exception:  # noqa: BLE001
                    img_count = 0
                    path_count = 0

                if img_count > 0:
                    raster_image_pages.append(page_no)
                if path_count >= 80:
                    diagram_pages.append(page_no)
                if char_count < SCANNED_PAGE_MAX_CHARS and (img_count > 0 or path_count >= 10):
                    scanned_pages.append(page_no)

                if allow_smart_skip or always_build_doc:
                    page_texts.append(raw_txt)
            finally:
                page.close()
    finally:
        pdf.close()

    # Book / long-prose heuristic: if >= 85% of pages carry rich extractable text and almost
    # none are scanned or vector diagrams, scattered decorative chapter ornaments should NOT
    # force expensive cloud parsing or slow pure-Python pdfplumber re-parsing.
    prose_ratio = rich_text_pages / max(1, page_count)
    scanned_ratio = len(scanned_pages) / max(1, page_count)
    is_large_prose_book = (
        prose_ratio >= 0.85
        and scanned_ratio <= 0.05
        and len(diagram_pages) <= max(2, int(page_count * 0.03))
    )

    effective_raster_pages = [] if is_large_prose_book else raster_image_pages
    effective_scanned_pages = [] if is_large_prose_book else scanned_pages
    effective_diagram_pages = [] if is_large_prose_book else diagram_pages

    reasons: list[str] = []
    if effective_scanned_pages:
        reasons.append(f"scanned_or_low_text_pages={effective_scanned_pages[:5]}")
    if effective_raster_pages:
        reasons.append(f"embedded_image_pages={effective_raster_pages[:5]}")
    if effective_diagram_pages:
        reasons.append(f"vector_diagram_pages={effective_diagram_pages[:5]}")

    report = PdfComplexityReport(
        page_count=page_count,
        is_simple_text_only=len(reasons) == 0,
        reasons=reasons,
        scanned_pages=effective_scanned_pages,
        diagram_pages=effective_diagram_pages,
        raster_image_pages=effective_raster_pages,
        table_pages=[],
        multi_column_pages=[],
    )

    parsed_doc: ParsedDocument | None = None
    if (allow_smart_skip and report.is_simple_text_only) or always_build_doc:
        pages = [
            ParsedPage(
                page_no=idx,
                markdown=_format_pdfium_page_markdown(txt),
                tables=[],
                figures=[],
            )
            for idx, txt in enumerate(page_texts, start=1)
        ]
        parsed_doc = ParsedDocument(
            filename=filename,
            page_count=max(1, len(pages), page_count),
            pages=pages or [ParsedPage(page_no=1, markdown="")],
            doc_kind="other",
            parser_tier=parser_tier,
        )

    return report, parsed_doc


def count_pdf_pages(data: bytes) -> int:
    """Fast C-speed PDF page count using `pypdfium2`."""
    import pypdfium2

    pdf = pypdfium2.PdfDocument(data)
    try:
        return max(1, len(pdf))
    finally:
        pdf.close()


def _bbox_overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def _is_multi_column_page(words: list[dict[str, Any]], page_width: float) -> bool:
    """Detect 2+ column layouts by checking for a vertical whitespace gutter splitting text lines."""
    if len(words) < MULTI_COLUMN_MIN_WORDS or page_width <= 0:
        return False

    mid_lo = page_width * 0.44
    mid_hi = page_width * 0.56
    # Group words into approximate horizontal bands (8pt vertical buckets)
    bands: dict[int, list[tuple[float, float]]] = {}
    crossing_center = 0
    for w in words:
        x0 = float(w.get("x0", 0.0))
        x1 = float(w.get("x1", 0.0))
        top = float(w.get("top", 0.0))
        if x0 < mid_lo and x1 > mid_hi:
            crossing_center += 1
        band_key = int(top // 8)
        bands.setdefault(band_key, []).append((x0, x1))

    dual_side_bands = 0
    for spans in bands.values():
        has_left = any(x1 <= mid_hi for _, x1 in spans)
        has_right = any(x0 >= mid_lo for x0, _ in spans)
        crosses = any(x0 < mid_lo and x1 > mid_hi for x0, x1 in spans)
        if has_left and has_right and not crosses:
            dual_side_bands += 1

    return dual_side_bands >= 8 and crossing_center <= max(3, int(len(bands) * 0.15))


def _filter_non_decorative_pdf_images(
    page_images: list[list[dict[str, Any]]],
    page_count: int,
) -> dict[int, int]:
    """Return `{page_no: non_decorative_raster_count}`, filtering logos repeated across pages."""
    # Track approximate `(round(w), round(h), round(x0), round(top))` signatures across pages
    sig_counts: Counter[tuple[int, int, int, int]] = Counter()
    per_page_sigs: list[list[tuple[int, int, int, int]]] = []

    for imgs in page_images:
        sigs: list[tuple[int, int, int, int]] = []
        for img in imgs:
            w = float(img.get("width", 0.0) or 0.0)
            h = float(img.get("height", 0.0) or 0.0)
            if w < MIN_RASTER_PT or h < MIN_RASTER_PT:
                continue
            ratio = max(w, h) / max(1.0, min(w, h))
            if ratio > MAX_FIGURE_ASPECT_RATIO:
                continue
            sig = (
                round(w / 8.0),
                round(h / 8.0),
                round(float(img.get("x0", 0.0)) / 12.0),
                round(float(img.get("top", 0.0)) / 12.0),
            )
            sigs.append(sig)
        for unique_sig in set(sigs):
            sig_counts[unique_sig] += 1
        per_page_sigs.append(sigs)

    repeat_threshold = max(3, int(page_count * 0.3)) if page_count >= 3 else page_count + 1
    out: dict[int, int] = {}
    for idx, sigs in enumerate(per_page_sigs, start=1):
        meaningful = [s for s in sigs if sig_counts[s] < repeat_threshold]
        if meaningful:
            out[idx] = len(meaningful)
    return out


def inspect_and_maybe_parse_simple_pdf(
    data: bytes,
    filename: str,
    *,
    allow_smart_skip: bool = True,
) -> tuple[PdfComplexityReport, ParsedDocument | None]:
    """Single-pass PDF pre-flight; immediately builds ParsedDocument on Smart Skip without re-opening pdfplumber."""
    page_count = count_pdf_pages(data)
    if page_count >= LARGE_PDF_FAST_THRESHOLD:
        return _inspect_and_parse_large_pdf_pdfium(
            data,
            filename,
            allow_smart_skip=allow_smart_skip,
            always_build_doc=False,
            parser_tier="local_smart_skip",
        )

    import pdfplumber

    scanned_pages: list[int] = []
    diagram_pages: list[int] = []
    table_pages: list[int] = []
    multi_column_pages: list[int] = []
    raw_page_images: list[list[dict[str, Any]]] = []
    page_char_counts: list[int] = []
    page_has_visuals: list[bool] = []

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        page_count = max(page_count, len(pdf.pages))
        for page_no, page in enumerate(pdf.pages, start=1):
            text_val = (page.extract_text() or "").strip()
            char_count = len(text_val)
            page_char_counts.append(char_count)

            imgs = list(page.images or [])
            raw_page_images.append(imgs)

            # Detect structured tables and exclude their bounding boxes from vector-diagram counts
            found_tables = page.find_tables() or []
            table_bboxes: list[tuple[float, float, float, float]] = []
            for tbl in found_tables:
                extracted = tbl.extract() or []
                non_empty_rows = [r for r in extracted if r and any(safe_text(c) for c in r)]
                max_cols = max((len(r) for r in non_empty_rows), default=0)
                if len(non_empty_rows) >= 2 and max_cols >= 2:
                    table_bboxes.append(tuple(float(v) for v in tbl.bbox))  # type: ignore[arg-type]
            if table_bboxes:
                table_pages.append(page_no)

            # Inspect vector graphics (boxes, arrows, flowcharts, architecture diagrams) outside tables
            page_w = float(page.width or 1.0)
            non_table_curves = 0
            non_table_primitives = 0

            for curve in page.curves or []:
                bbox = (
                    float(curve.get("x0", 0.0)),
                    float(curve.get("top", 0.0)),
                    float(curve.get("x1", 0.0)),
                    float(curve.get("bottom", 0.0)),
                )
                if not any(_bbox_overlaps(bbox, tb) for tb in table_bboxes):
                    non_table_curves += 1
                    non_table_primitives += 1

            for shape in list(page.lines or []) + list(page.rects or []):
                x0 = float(shape.get("x0", 0.0))
                x1 = float(shape.get("x1", 0.0))
                top = float(shape.get("top", 0.0))
                bottom = float(shape.get("bottom", 0.0))
                w = abs(x1 - x0)
                h = abs(bottom - top)
                # Ignore simple full-width header/footer divider rules or tiny bullet dots
                if w > page_w * 0.75 and h < 3.0:
                    continue
                if w < 4.0 and h < 4.0:
                    continue
                bbox = (x0, top, x1, bottom)
                if not any(_bbox_overlaps(bbox, tb) for tb in table_bboxes):
                    non_table_primitives += 1

            if (
                non_table_curves >= VECTOR_CURVE_DIAGRAM_THRESHOLD
                or non_table_primitives >= VECTOR_PRIMITIVE_DIAGRAM_THRESHOLD
            ):
                diagram_pages.append(page_no)

            has_visual = bool(imgs) or non_table_primitives >= 5
            page_has_visuals.append(has_visual)

            if char_count < SCANNED_PAGE_MAX_CHARS and has_visual:
                scanned_pages.append(page_no)

            # Check multi-column layout on prose-heavy pages without tables
            if char_count >= SCANNED_PAGE_MAX_CHARS and not table_bboxes:
                words = page.extract_words(keep_blank_chars=False, use_text_flow=False) or []
                if _is_multi_column_page(words, page_w):
                    multi_column_pages.append(page_no)

            if hasattr(page, "flush_cache"):
                page.flush_cache()

        meaningful_imgs = _filter_non_decorative_pdf_images(raw_page_images, page_count)
        raster_image_pages = sorted(meaningful_imgs.keys())

        # If the entire PDF has almost no extractable text at all, treat page 1+ as scanned
        if sum(page_char_counts) < SCANNED_PAGE_MAX_CHARS and not scanned_pages and any(page_has_visuals):
            scanned_pages = [i + 1 for i, has_v in enumerate(page_has_visuals) if has_v]

        reasons: list[str] = []
        if scanned_pages:
            reasons.append(f"scanned_or_low_text_pages={scanned_pages[:5]}")
        if raster_image_pages:
            reasons.append(f"embedded_image_pages={raster_image_pages[:5]}")
        if diagram_pages:
            reasons.append(f"vector_diagram_pages={diagram_pages[:5]}")
        if table_pages:
            reasons.append(f"table_pages={table_pages[:5]}")
        if multi_column_pages:
            reasons.append(f"multi_column_pages={multi_column_pages[:5]}")

        report = PdfComplexityReport(
            page_count=max(1, page_count),
            is_simple_text_only=len(reasons) == 0,
            reasons=reasons,
            scanned_pages=scanned_pages,
            diagram_pages=diagram_pages,
            raster_image_pages=raster_image_pages,
            table_pages=table_pages,
            multi_column_pages=multi_column_pages,
        )

        parsed_doc: ParsedDocument | None = None
        if allow_smart_skip and report.is_simple_text_only:
            median_font = _compute_median_font_size(pdf)
            pages = [
                ParsedPage(
                    page_no=page_no,
                    markdown=_page_lines_with_headings(page, median_font, []),
                    tables=[],
                    figures=[],
                )
                for page_no, page in enumerate(pdf.pages, start=1)
            ]
            parsed_doc = ParsedDocument(
                filename=filename,
                page_count=max(1, len(pages), report.page_count),
                pages=pages or [ParsedPage(page_no=1, markdown="")],
                doc_kind="other",
                parser_tier="local_smart_skip",
            )

        return report, parsed_doc


def inspect_pdf_complexity(data: bytes) -> PdfComplexityReport:
    """Fast local PDF pre-flight to decide Smart Skip (0 credits) vs. cloud/vision cascade."""
    report, _ = inspect_and_maybe_parse_simple_pdf(data, "", allow_smart_skip=False)
    return report


def _compute_median_font_size(pdf: Any) -> float:
    sizes: list[float] = []
    for page in pdf.pages[:15]:
        for ch in page.chars or []:
            txt = ch.get("text", "")
            if txt and not txt.isspace():
                sz = float(ch.get("size", 0.0) or 0.0)
                if 5.0 <= sz <= 72.0:
                    sizes.append(round(sz, 1))
    if not sizes:
        return 10.5
    return float(statistics.median(sizes))


def _page_lines_with_headings(
    page: Any,
    median_font_size: float,
    exclude_bboxes: list[tuple[float, float, float, float]],
) -> str:
    """Extract page text into clean Markdown paragraphs with font-size-based heading prefixes."""
    words = page.extract_words(extra_attrs=["size", "fontname"], keep_blank_chars=False, use_text_flow=False) or []
    filtered_words: list[dict[str, Any]] = []
    for w in words:
        bbox = (
            float(w.get("x0", 0.0)),
            float(w.get("top", 0.0)),
            float(w.get("x1", 0.0)),
            float(w.get("bottom", 0.0)),
        )
        if any(_bbox_overlaps(bbox, tb) for tb in exclude_bboxes):
            continue
        filtered_words.append(w)

    if not filtered_words:
        if not exclude_bboxes:
            return (page.extract_text() or "").strip()
        return ""

    # Group words into visual lines by vertical proximity (tolerance ~3pt)
    filtered_words.sort(key=lambda w: (round(float(w.get("top", 0.0)) / 3.0), float(w.get("x0", 0.0))))
    visual_lines: list[dict[str, Any]] = []
    for w in filtered_words:
        top = float(w.get("top", 0.0))
        bottom = float(w.get("bottom", top))
        size = float(w.get("size", median_font_size) or median_font_size)
        fontname = str(w.get("fontname", "")).lower()
        if visual_lines and abs(top - visual_lines[-1]["top"]) <= 3.5:
            line = visual_lines[-1]
            line["words"].append(w["text"])
            line["sizes"].append(size)
            line["bottom"] = max(line["bottom"], bottom)
            line["is_bold"] = line["is_bold"] and ("bold" in fontname or "black" in fontname or "semibold" in fontname)
        else:
            visual_lines.append(
                {
                    "top": top,
                    "bottom": bottom,
                    "words": [w["text"]],
                    "sizes": [size],
                    "is_bold": ("bold" in fontname or "black" in fontname or "semibold" in fontname),
                }
            )

    paragraphs: list[str] = []
    current_para: list[str] = []
    prev_bottom: float | None = None

    def _flush() -> None:
        nonlocal current_para
        if current_para:
            paragraphs.append(" ".join(current_para).strip())
            current_para = []

    for line in visual_lines:
        line_text = " ".join(line["words"]).strip()
        if not line_text:
            continue
        line_size = statistics.median(line["sizes"]) if line["sizes"] else median_font_size
        gap = (line["top"] - prev_bottom) if prev_bottom is not None else 0.0
        prev_bottom = line["bottom"]

        is_short_heading_candidate = 2 <= len(line_text) <= 120 and not line_text.endswith(".")
        if is_short_heading_candidate and line_size >= median_font_size * 1.45:
            _flush()
            paragraphs.append(f"# {line_text}")
            continue
        if is_short_heading_candidate and (
            line_size >= median_font_size * 1.20 or (line["is_bold"] and line_size >= median_font_size * 1.05 and gap > 8.0)
        ):
            _flush()
            paragraphs.append(f"## {line_text}")
            continue

        if gap > max(10.0, line_size * 0.9):
            _flush()
        current_para.append(line_text)

    _flush()
    return "\n\n".join(paragraphs)


def _extract_pdf_raster_figures(
    data: bytes,
    page_count: int,
    *,
    max_figures: int | None = None,
) -> dict[int, list[ParsedFigure]]:
    """Extract non-decorative embedded raster images per page using `pypdf` (BSD-3-Clause)."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    raw_by_page: list[list[tuple[str, bytes]]] = []
    hash_page_counts: Counter[str] = Counter()
    total_extracted = 0
    hard_cap = max(1, int(max_figures)) if max_figures is not None else None

    for page in reader.pages:
        if hard_cap is not None and total_extracted >= hard_cap:
            raw_by_page.append([])
            continue
        page_imgs: list[tuple[str, bytes]] = []
        seen_on_page: set[str] = set()
        try:
            images_iter = list(page.images)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed listing embedded images on PDF page: %s", exc)
            images_iter = []
        for img_file in images_iter:
            if hard_cap is not None and total_extracted >= hard_cap:
                break
            try:
                blob = img_file.data
            except Exception as exc:  # noqa: BLE001
                logger.debug("Skipping unreadable PDF image object: %s", exc)
                continue
            if not blob:
                continue
            png_bytes = _normalize_image_bytes(blob)
            if not png_bytes:
                continue
            h = hashlib.sha256(png_bytes).hexdigest()
            if h in seen_on_page:
                continue
            seen_on_page.add(h)
            page_imgs.append((h, png_bytes))
            total_extracted += 1
        for h in seen_on_page:
            hash_page_counts[h] += 1
        raw_by_page.append(page_imgs)

    repeat_threshold = max(3, int(page_count * 0.3)) if page_count >= 3 else page_count + 1
    figures_by_page: dict[int, list[ParsedFigure]] = {}
    pic_counter = 0
    for page_no, imgs in enumerate(raw_by_page, start=1):
        for h, png_bytes in imgs:
            if hash_page_counts[h] >= repeat_threshold:
                continue
            figures_by_page.setdefault(page_no, []).append(
                ParsedFigure(
                    picture_id=f"#/pictures/p{page_no}_{pic_counter}",
                    page_no=page_no,
                    caption="",
                    png_bytes=png_bytes,
                    source="pdf_raster",
                )
            )
            pic_counter += 1
    return figures_by_page


def _render_pdf_pages_png(data: bytes, page_numbers: list[int]) -> dict[int, bytes]:
    """Render selected 1-based PDF pages to PNG using `pypdfium2` (for vector diagrams / scans)."""
    if not page_numbers:
        return {}
    import pypdfium2

    rendered: dict[int, bytes] = {}
    pdf = pypdfium2.PdfDocument(data)
    try:
        total = len(pdf)
        for page_no in sorted(set(page_numbers)):
            if page_no < 1 or page_no > total:
                continue
            page = pdf[page_no - 1]
            try:
                bitmap = page.render(scale=PDF_RENDER_SCALE)
                pil_img: Image.Image = bitmap.to_pil()
                if pil_img.width >= MIN_FIGURE_DIM_PX and pil_img.height >= MIN_FIGURE_DIM_PX:
                    buf = io.BytesIO()
                    pil_img.convert("RGB").save(buf, format="PNG")
                    rendered[page_no] = buf.getvalue()
            finally:
                page.close()
    finally:
        pdf.close()
    return rendered


def parse_pdf_local(
    data: bytes,
    filename: str,
    *,
    complexity: PdfComplexityReport | None = None,
    include_vision_crops: bool = True,
    parser_tier: str = "local_pdf",
) -> ParsedDocument:
    """Parse PDF locally with `pdfplumber` + `pypdf` + `pypdfium2` (0 cloud parser credits)."""
    import pdfplumber

    report = complexity or inspect_pdf_complexity(data)
    raster_by_page: dict[int, list[ParsedFigure]] = {}
    rendered_pages: dict[int, bytes] = {}

    if include_vision_crops:
        from src.kc.core.config import settings

        max_render = max(1, int(getattr(settings, "pdf_max_rendered_pages", 25)))
        try:
            raster_by_page = _extract_pdf_raster_figures(
                data,
                report.page_count,
                max_figures=max_render if report.page_count >= LARGE_PDF_FAST_THRESHOLD else None,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("PDF raster figure extraction failed for %s: %s", filename, exc)
            raster_by_page = {}

        # Render pages that contain vector diagrams or scanned content (which `pypdf.images` misses)
        pages_to_render = sorted(set(report.diagram_pages) | set(report.scanned_pages))
        if pages_to_render:
            if len(pages_to_render) > max_render:
                logger.warning(
                    "PDF %s has %d visual/scanned pages; rendering first %d (pdf_max_rendered_pages)",
                    filename,
                    len(pages_to_render),
                    max_render,
                )
            try:
                rendered_pages = _render_pdf_pages_png(data, pages_to_render[:max_render])
            except Exception as exc:  # noqa: BLE001
                logger.warning("PDF page rendering failed for %s: %s", filename, exc)
                rendered_pages = {}

    # Fast C-speed text extraction for large PDFs (>= 40 pages) so Tier-3 fallback never takes 20+ min
    if report.page_count >= LARGE_PDF_FAST_THRESHOLD:
        _, fast_doc = _inspect_and_parse_large_pdf_pdfium(
            data,
            filename,
            allow_smart_skip=False,
            always_build_doc=True,
            parser_tier=parser_tier,
        )
        if fast_doc is not None:
            if include_vision_crops and (rendered_pages or raster_by_page):
                for p in fast_doc.pages:
                    if p.page_no in rendered_pages:
                        p.figures.append(
                            ParsedFigure(
                                picture_id=f"#/page_render/{p.page_no}",
                                page_no=p.page_no,
                                caption=f"Page {p.page_no} visual content",
                                png_bytes=rendered_pages[p.page_no],
                                source="page_render",
                            )
                        )
                    elif p.page_no in raster_by_page:
                        p.figures.extend(raster_by_page[p.page_no])
            return fast_doc

    pages: list[ParsedPage] = []
    table_idx = 0

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        median_font = _compute_median_font_size(pdf)
        for page_no, page in enumerate(pdf.pages, start=1):
            tables: list[ParsedTable] = []
            table_bboxes: list[tuple[float, float, float, float]] = []

            for tbl in page.find_tables() or []:
                extracted = tbl.extract() or []
                clean_rows = [[safe_text(cell).replace("\n", " ") for cell in row] for row in extracted if row]
                clean_rows = [r for r in clean_rows if any(r)]
                if len(clean_rows) < 2 or max(len(r) for r in clean_rows) < 2:
                    continue
                table_bboxes.append(tuple(float(v) for v in tbl.bbox))  # type: ignore[arg-type]
                columns = clean_rows[0]
                body_rows = clean_rows[1:]
                md_tbl = format_markdown_table(columns, body_rows)
                if md_tbl:
                    tables.append(
                        ParsedTable(
                            table_id=f"#/tables/{table_idx}",
                            page_no=page_no,
                            columns=columns,
                            rows=body_rows,
                            markdown=md_tbl,
                        )
                    )
                    table_idx += 1

            page_md = _page_lines_with_headings(page, median_font, table_bboxes)

            page_figures: list[ParsedFigure] = []
            if include_vision_crops:
                if page_no in rendered_pages:
                    # Full page render captures vector architecture diagrams and scanned pages cleanly
                    page_figures.append(
                        ParsedFigure(
                            picture_id=f"#/page_render/{page_no}",
                            page_no=page_no,
                            caption=f"Page {page_no} visual content",
                            png_bytes=rendered_pages[page_no],
                            source="page_render",
                        )
                    )
                else:
                    page_figures.extend(raster_by_page.get(page_no, []))

            pages.append(
                ParsedPage(
                    page_no=page_no,
                    markdown=page_md,
                    tables=tables,
                    figures=page_figures,
                )
            )
            if hasattr(page, "flush_cache"):
                page.flush_cache()

    return ParsedDocument(
        filename=filename,
        page_count=max(1, len(pages), report.page_count),
        pages=pages or [ParsedPage(page_no=1, markdown="")],
        doc_kind="other",
        parser_tier=parser_tier,
    )
