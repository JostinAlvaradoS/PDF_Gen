"""
PDF / DOCX → JSON block extractor
Blocks: { id, type, page, content|headers+rows, width?, height? }
Types: h1 | h2 | h3 | text | table | image | bullet
"""
import re, base64, uuid
import pdfplumber
import fitz
from docx import Document as DocxDocument
from docx.oxml.ns import qn
from io import BytesIO


# ── Noise patterns (repeated PDF headers/footers) ──────────────────────────────
NOISE_RE = re.compile(
    r"(EMPRESA PÚBLICA METROPOLITANA|DE HÁBITAT Y VIVIENDA|"
    r"MANUAL DE\s+PROCESOS|Nombre del Manual:|VERSIÓN:|CÓDIGO:|"
    r"Página \d+ de \d+|Dirección de Planificación FO)",
    re.IGNORECASE,
)

_STEP_RE = re.compile(r"^\s*(\d+[\.\)]\s|paso\s+\d|step\s+\d|etapa\s+\d)", re.I)


def _auto_interactive(blocks: list[dict]) -> list[dict]:
    """
    Promote top-level headings to step blocks so the guide mode activates.
    h1 → step (preferred); fallback to h2 if no h1 present.
    """
    result = list(blocks)

    h1_count = sum(1 for b in result if b["type"] == "h1")
    h2_count = sum(1 for b in result if b["type"] == "h2")
    promote  = "h1" if h1_count >= 1 else ("h2" if h2_count >= 2 else None)
    if promote:
        for b in result:
            if b["type"] == promote:
                b["type"]        = "step"
                b["title"]       = b.pop("content", "")
                b["description"] = ""

    return result


def _is_noise(text: str) -> bool:
    t = text.strip()
    if not t or len(t) < 2:
        return True
    return bool(NOISE_RE.search(t))


def _bbox_overlap(b1, b2, threshold=0.4) -> bool:
    x0, x1 = max(b1[0], b2[0]), min(b1[2], b2[2])
    y0, y1 = max(b1[1], b2[1]), min(b1[3], b2[3])
    if x1 <= x0 or y1 <= y0:
        return False
    area = (x1 - x0) * (y1 - y0)
    b1_area = max((b1[2] - b1[0]) * (b1[3] - b1[1]), 1)
    return area / b1_area > threshold


def _classify(text: str, size: float, flags: int) -> str:
    bold = bool(flags & (1 << 4))
    upper = text.strip().isupper()
    if size >= 14 or (size >= 12 and (bold or upper)):
        return "h1"
    if size >= 11 and (bold or upper):
        return "h2"
    if size >= 10 and bold:
        return "h3"
    return "text"


# ── Font-size lookup from PyMuPDF ──────────────────────────────────────────────
def _build_font_map(pdf_bytes: bytes) -> dict:
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    fmap = {}
    for pnum in range(len(doc)):
        page = doc[pnum]
        infos = []
        for block in page.get_text("dict")["blocks"]:
            if block["type"] != 0:
                continue
            for line in block["lines"]:
                for span in line["spans"]:
                    infos.append((span["text"], span["size"], span["flags"]))
        fmap[pnum] = infos
    doc.close()
    return fmap


def _font_for(fmap, page_num, snippet):
    snippet15 = snippet[:15]
    for text, size, flags in fmap.get(page_num, []):
        if snippet15 in text:
            return size, flags
    return 10.0, 0


# ── PDF Extraction ─────────────────────────────────────────────────────────────
def extract_pdf(pdf_bytes: bytes) -> list[dict]:
    fmap = _build_font_map(pdf_bytes)
    blocks = []

    # ── Text + Tables via pdfplumber ──────────────────────────────────────────
    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
        for page_num, page in enumerate(pdf.pages):
            table_settings = {
                "vertical_strategy": "lines",
                "horizontal_strategy": "lines",
                "snap_tolerance": 3,
            }
            tables = page.find_tables(table_settings)
            table_bboxes = [t.bbox for t in tables]
            seen_table_bboxes = set()

            # ── Text outside tables ───────────────────────────────────────────
            words = page.extract_words(x_tolerance=3, y_tolerance=3) or []
            free_words = [
                w for w in words
                if not any(
                    _bbox_overlap(
                        (w["x0"], w["top"], w["x1"], w["bottom"]), tb
                    )
                    for tb in table_bboxes
                )
            ]

            # Group by Y bucket → lines → paragraphs
            line_map: dict[int, list] = {}
            for w in free_words:
                bucket = round(w["top"] / 5) * 5
                line_map.setdefault(bucket, []).append(w)

            prev_y = None
            current: list[str] = []
            paras: list[str] = []
            for y in sorted(line_map):
                line_words = sorted(line_map[y], key=lambda w: w["x0"])
                line_text = " ".join(w["text"] for w in line_words)
                if prev_y is not None and (y - prev_y) > 14:
                    if current:
                        paras.append("\n".join(current))
                        current = []
                current.append(line_text)
                prev_y = y
            if current:
                paras.append("\n".join(current))

            for para in paras:
                para = para.strip()
                if _is_noise(para):
                    continue
                size, flags = _font_for(fmap, page_num, para)
                btype = _classify(para, size, flags)
                # Detect bullet lists
                if re.match(r"^[•\-\*]\s+", para) or re.match(r"^\d+\.\s+", para):
                    btype = "bullet"
                blocks.append({
                    "id": str(uuid.uuid4()),
                    "type": btype,
                    "page": page_num + 1,
                    "content": para,
                })

            # ── Tables ────────────────────────────────────────────────────────
            for t in tables:
                # Deduplicate overlapping table detections
                bbox_key = tuple(round(x) for x in t.bbox)
                if bbox_key in seen_table_bboxes:
                    continue
                seen_table_bboxes.add(bbox_key)

                data = t.extract()
                if not data or len(data) < 1:
                    continue

                cleaned = []
                for row in data:
                    clean_row = [(c or "").strip().replace("\n", " ") for c in row]
                    if any(clean_row):
                        cleaned.append(clean_row)

                if not cleaned:
                    continue

                # Determine if first row is header
                headers = cleaned[0]
                rows = cleaned[1:] if len(cleaned) > 1 else []

                # Skip tables that are pure noise
                all_text = " ".join(headers + [c for r in rows for c in r])
                if _is_noise(all_text) or not all_text.strip():
                    continue

                blocks.append({
                    "id": str(uuid.uuid4()),
                    "type": "table",
                    "page": page_num + 1,
                    "headers": headers,
                    "rows": rows,
                })

    # ── Images via PyMuPDF ────────────────────────────────────────────────────
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    seen_xrefs = set()
    for pnum in range(len(doc)):
        page = doc[pnum]
        for img_info in page.get_images(full=True):
            xref = img_info[0]
            if xref in seen_xrefs:
                continue
            seen_xrefs.add(xref)
            try:
                img_data = doc.extract_image(xref)
                w, h = img_data["width"], img_data["height"]
                if w < 150 or h < 100:
                    continue  # skip small logos/icons
                b64 = base64.b64encode(img_data["image"]).decode()
                ext = img_data["ext"]
                blocks.append({
                    "id": str(uuid.uuid4()),
                    "type": "image",
                    "page": pnum + 1,
                    "content": f"data:image/{ext};base64,{b64}",
                    "width": w,
                    "height": h,
                    "filename": f"img_{xref}.{ext}",
                })
            except Exception:
                pass
    doc.close()

    # Sort by page
    blocks.sort(key=lambda b: b["page"])
    return _auto_interactive(blocks)


# ── DOCX Extraction ───────────────────────────────────────────────────────────
def extract_docx(docx_bytes: bytes) -> list[dict]:
    doc = DocxDocument(BytesIO(docx_bytes))
    blocks = []
    para_num = 0

    # Map docx heading styles → (block_type, level)
    # Supports English, Spanish and numbered variants
    HEADING_MAP: dict[str, tuple[str, int]] = {}
    _LEVEL_NAMES = [
        # English
        "Heading 1","Heading 2","Heading 3","Heading 4",
        "Heading 5","Heading 6","Heading 7","Heading 8","Heading 9",
        # Spanish
        "Título 1","Título 2","Título 3","Título 4",
        "Título 5","Título 6","Título 7","Título 8","Título 9",
        # Portuguese
        "Título1","Título2","Título3","Título4",
        # French
        "Titre 1","Titre 2","Titre 3","Titre 4",
    ]
    for _name in _LEVEL_NAMES:
        # Extract trailing digit as level
        _m = re.search(r"(\d)$", _name)
        if _m:
            _lvl = int(_m.group(1))
            _btype = "h1" if _lvl == 1 else "h2" if _lvl == 2 else "h3"
            HEADING_MAP[_name] = (_btype, _lvl)
    # Special cases
    HEADING_MAP["Title"]   = ("h1", 1)
    HEADING_MAP["Título"]  = ("h1", 1)
    HEADING_MAP["Subtitle"]= ("h2", 2)

    def _para_type(para) -> tuple[str, int]:
        """Returns (block_type, heading_level). level=0 means not a heading."""
        style_name = para.style.name if para.style else ""
        if style_name in HEADING_MAP:
            return HEADING_MAP[style_name]
        # Detect by formatting fallback
        text = para.text.strip()
        runs = para.runs
        all_bold = runs and all(r.bold for r in runs if r.text.strip())
        if all_bold and text.isupper():
            return ("h2", 2)
        if all_bold:
            return ("h3", 3)
        if para.style and "List" in para.style.name:
            return ("bullet", 0)
        return ("text", 0)

    for element in doc.element.body:
        tag = element.tag.split("}")[-1] if "}" in element.tag else element.tag

        if tag == "p":
            from docx.text.paragraph import Paragraph as DocxPara
            para = DocxPara(element, doc)
            text = para.text.strip()
            if not text:
                continue
            btype, level = _para_type(para)
            block: dict = {
                "id": str(uuid.uuid4()),
                "type": btype,
                "page": 1,
                "content": text,
            }
            if level > 0:
                block["level"] = level
            blocks.append(block)
            para_num += 1

        elif tag == "tbl":
            from docx.table import Table as DocxTable
            table = DocxTable(element, doc)
            rows_data = []
            for row in table.rows:
                cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                if any(cells):
                    rows_data.append(cells)

            if not rows_data:
                continue

            blocks.append({
                "id": str(uuid.uuid4()),
                "type": "table",
                "page": 1,
                "headers": rows_data[0] if rows_data else [],
                "rows": rows_data[1:] if len(rows_data) > 1 else [],
            })

    # Extract images from docx
    for rel in doc.part.rels.values():
        if "image" in rel.reltype:
            try:
                img_bytes = rel.target_part.blob
                ext = rel.target_part.content_type.split("/")[-1]
                b64 = base64.b64encode(img_bytes).decode()
                blocks.append({
                    "id": str(uuid.uuid4()),
                    "type": "image",
                    "page": 1,
                    "content": f"data:image/{ext};base64,{b64}",
                    "width": 0,
                    "height": 0,
                    "filename": f"img_{uuid.uuid4().hex[:8]}.{ext}",
                })
            except Exception:
                pass

    return _auto_interactive(blocks)
