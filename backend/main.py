"""
DocEditor Backend – FastAPI
Endpoints:
  POST /extract          → upload PDF/DOCX, get JSON blocks
  POST /export-zip       → send blocks JSON, get .zip download
"""
import json, zipfile, io, re, base64, os
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Any
from extractor import extract_pdf, extract_docx

app = FastAPI(title="DocEditor API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── /extract ──────────────────────────────────────────────────────────────────
@app.post("/extract")
async def extract(file: UploadFile = File(...)):
    content = await file.read()
    fname = (file.filename or "").lower()

    if fname.endswith(".pdf"):
        blocks = extract_pdf(content)
    elif fname.endswith(".docx"):
        blocks = extract_docx(content)
    else:
        raise HTTPException(400, "Only PDF and DOCX supported")

    return JSONResponse({"blocks": blocks, "filename": file.filename})


# ── /export-zip ───────────────────────────────────────────────────────────────
class ExportRequest(BaseModel):
    blocks: list[Any]
    title: str = "Documento"

@app.post("/export-zip")
async def export_zip(req: ExportRequest):
    blocks = req.blocks
    title = req.title

    # Separate images & videos → save to assets/
    image_map: dict[str, str] = {}   # block_id → filename
    video_map: dict[str, str] = {}   # block_id → filename
    assets: dict[str, bytes] = {}    # filename → bytes

    for b in blocks:
        if b.get("type") == "image":
            data_url = b.get("content", "")
            if data_url.startswith("data:"):
                header, b64data = data_url.split(",", 1)
                ext = header.split("/")[1].split(";")[0]
                fname = b.get("filename") or f"img_{b['id'][:8]}.{ext}"
                assets[f"assets/{fname}"] = base64.b64decode(b64data)
                image_map[b["id"]] = f"assets/{fname}"

        elif b.get("type") == "video":
            data_url = b.get("src", "")
            if data_url.startswith("data:"):
                header, b64data = data_url.split(",", 1)
                mime = header.split(";")[0].split(":")[1]
                ext = mime.split("/")[1] if "/" in mime else "mp4"
                fname = b.get("caption") or f"video_{b['id'][:8]}.{ext}"
                if not fname.endswith(f".{ext}"):
                    fname = f"{fname}.{ext}"
                fname = re.sub(r"[^\w.\-]", "_", fname)
                assets[f"assets/{fname}"] = base64.b64decode(b64data)
                video_map[b["id"]] = f"assets/{fname}"

    # Build HTML
    html = _build_html(blocks, image_map, video_map, title)

    # Pack ZIP
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("index.html", html)
        for fname, data in assets.items():
            zf.writestr(fname, data)

    buf.seek(0)
    safe_title = re.sub(r"[^\w\-]", "_", title)[:40]
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{safe_title}.zip"'},
    )


# ── Slug helper ───────────────────────────────────────────────────────────────
def _slug(text: str) -> str:
    import unicodedata
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode()
    text = re.sub(r"[^\w\s-]", "", text).strip().lower()
    return re.sub(r"[\s_-]+", "-", text)[:60]


# ── HTML Generator ─────────────────────────────────────────────────────────────
def _build_html(blocks: list, image_map: dict, video_map: dict, title: str) -> str:

    def escape(s: str) -> str:
        return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    # ── Collect headings for TOC ──────────────────────────────────────────────
    headings = []
    slug_count: dict[str, int] = {}
    heading_slugs: dict[str, str] = {}   # block id → slug

    for b in blocks:
        if b.get("type") in ("h1", "h2", "h3"):
            raw = _slug(b.get("content", ""))
            slug_count[raw] = slug_count.get(raw, 0) + 1
            slug = raw if slug_count[raw] == 1 else f"{raw}-{slug_count[raw]}"
            heading_slugs[b["id"]] = slug
            level = b.get("level", {"h1":1,"h2":2,"h3":3}[b["type"]])
            headings.append({"type": b["type"], "level": level, "content": b.get("content", ""), "slug": slug})

    # ── Build TOC HTML ────────────────────────────────────────────────────────
    toc_items = []
    counters = [0] * 10  # counters[1..9] for each heading level
    for h in headings:
        lvl = h.get("level", {"h1":1,"h2":2,"h3":3}.get(h["type"], 1))
        # Increment counter for this level, reset deeper ones
        counters[lvl] += 1
        for d in range(lvl + 1, 10):
            counters[d] = 0
        num = ".".join(str(counters[i]) for i in range(1, lvl + 1))

        # Visual properties scale with level
        indent  = (lvl - 1) * 14
        size    = max(10, 14 - (lvl - 1) * 1)
        weight  = "700" if lvl == 1 else "600" if lvl == 2 else "500" if lvl == 3 else "400"
        opacity = max(0.6, 1.0 - (lvl - 1) * 0.1)

        toc_items.append(
            f'<a href="#{h["slug"]}" class="toc-link toc-level-{lvl}" '
            f'style="padding-left:{indent+14}px;font-size:{size}px;font-weight:{weight};opacity:{opacity}">'
            f'<span class="toc-num">{num}</span>'
            f'{escape(h["content"])}</a>'
        )
    toc_html = "\n".join(toc_items)

    # ── Build content HTML ────────────────────────────────────────────────────
    parts = []
    table_idx = 0

    for b in blocks:
        btype = b.get("type", "text")
        bid   = b.get("id", "")

        if btype in ("h1", "h2", "h3"):
            slug  = heading_slugs.get(bid, bid)
            level = b.get("level", {"h1":1,"h2":2,"h3":3}[btype])
            text  = escape(b.get("content", ""))
            # Use native h1/h2/h3 tags for levels 1-3; div for deeper levels
            if level <= 3:
                tag      = btype
                css_class = f"doc-{tag}"
            else:
                tag      = "div"
                css_class = "doc-heading"
            parts.append(
                f'<div class="heading-wrap reveal">'
                f'<{tag} id="{slug}" class="{css_class}" data-level="{level}" data-id="{bid}">{text}</{tag}>'
                f'<a class="anchor-btn" href="#{slug}" title="Copiar enlace">🔗</a>'
                f'</div>'
            )

        elif btype == "text":
            content = escape(b.get("content", "")).replace("\n", "<br>")
            parts.append(f'<p class="doc-text reveal" data-id="{bid}">{content}</p>')

        elif btype == "bullet":
            content = escape(b.get("content", "")).replace("\n", "<br>")
            parts.append(f'<ul class="doc-ul reveal"><li class="doc-bullet" data-id="{bid}">{content}</li></ul>')

        elif btype == "table":
            headers = b.get("headers", [])
            rows    = b.get("rows", [])
            table_idx += 1
            tid = f"tbl-{table_idx}"
            total_rows = len(rows)

            filter_inputs = "".join(
                f'<th><input class="tbl-filter" data-col="{i}" data-table="{tid}" '
                f'placeholder="🔍 Filtrar…" autocomplete="off"></th>'
                for i in range(len(headers))
            )
            thead_cells = "".join(
                f'<th class="sortable" data-col="{i}" data-table="{tid}">'
                f'{escape(h)}<span class="sort-icon"></span></th>'
                for i, h in enumerate(headers)
            )
            tbody = ""
            for row in rows:
                cells = "".join(f"<td>{escape(c)}</td>" for c in row)
                tbody += f"<tr>{cells}</tr>"

            parts.append(
                f'<div class="table-wrapper reveal" data-id="{bid}">'
                f'<table id="{tid}">'
                f'<thead>'
                f'<tr class="header-row">{thead_cells}</tr>'
                f'<tr class="filter-row">{filter_inputs}</tr>'
                f'</thead>'
                f'<tbody>{tbody}</tbody>'
                f'</table>'
                f'<div class="table-info">{total_rows} fila{"s" if total_rows != 1 else ""}</div>'
                f'</div>'
            )

        elif btype == "image":
            src = image_map.get(bid, b.get("content", ""))
            alt = escape(b.get("filename", "imagen"))
            parts.append(
                f'<figure class="doc-image reveal" data-id="{bid}">'
                f'<img src="{src}" alt="{alt}" loading="lazy">'
                f'<figcaption>{alt}</figcaption>'
                f'</figure>'
            )

        elif btype == "annotation":
            content = escape(b.get("content", ""))
            parts.append(
                f'<div class="doc-annotation reveal" data-id="{bid}">{content}</div>'
            )

        elif btype == "video":
            src      = video_map.get(bid) or b.get("src", "")
            src_type = b.get("srcType", "url")
            caption  = escape(b.get("caption", ""))
            is_file  = src_type == "file" or src.startswith("data:")

            if is_file:
                media_tag = (
                    f'<video controls preload="metadata" style="width:100%;height:100%;display:block">'
                    f'<source src="{src}"><p style="color:#fff;padding:16px">Tu navegador no soporta video.</p>'
                    f'</video>'
                )
            else:
                # YouTube / Vimeo / direct URL
                embed = src
                yt = re.search(r"(?:youtube\.com/watch\?v=|youtu\.be/)([^&?/]+)", src)
                if yt:
                    embed = f"https://www.youtube.com/embed/{yt.group(1)}"
                vm = re.search(r"vimeo\.com/(\d+)", src)
                if vm:
                    embed = f"https://player.vimeo.com/video/{vm.group(1)}"

                if embed:
                    if re.search(r"\.(mp4|webm|ogg)(\?|$)", embed, re.I):
                        media_tag = (
                            f'<video controls preload="metadata" style="width:100%;height:100%;display:block">'
                            f'<source src="{embed}"><p style="color:#fff;padding:16px">Tu navegador no soporta video.</p>'
                            f'</video>'
                        )
                    else:
                        media_tag = (
                            f'<iframe src="{embed}" frameborder="0" style="width:100%;height:100%" '
                            f'allow="accelerometer; autoplay; clipboard-write; encrypted-media; '
                            f'gyroscope; picture-in-picture" allowfullscreen></iframe>'
                        )
                else:
                    media_tag = '<p style="color:#fff;padding:16px;font-size:13px">Video no disponible</p>'

            parts.append(
                f'<figure class="doc-video reveal" data-id="{bid}">'
                f'<div class="video-wrapper">{media_tag}</div>'
                f'{"<figcaption>" + caption + "</figcaption>" if caption else ""}'
                f'</figure>'
            )

        elif btype == "button":
            label     = escape(b.get("label", "Botón"))
            href      = b.get("href", "#")
            href_type = b.get("hrefType", "url")
            attach    = escape(b.get("attachName", ""))
            icon      = "📎" if href_type == "file" else "↗"
            dl_attr   = ' download' if href_type == "file" else ''
            parts.append(
                f'<div class="doc-button-wrap reveal" data-id="{bid}">'
                f'<a class="doc-btn" href="{href}"{dl_attr}>{icon} {label}'
                f'{"<span class=btn-attach>(" + attach + ")</span>" if attach else ""}'
                f'</a></div>'
            )

        elif btype == "callout":
            variant = b.get("variant", "info")
            content = escape(b.get("content", ""))
            parts.append(
                f'<div class="doc-callout doc-callout-{variant} reveal" data-id="{bid}">'
                f'<span class="callout-icon"></span>'
                f'<p>{content}</p>'
                f'</div>'
            )

        elif btype == "quote":
            content     = escape(b.get("content", ""))
            attribution = escape(b.get("attribution", ""))
            footer = f'<footer class="quote-attribution">— {attribution}</footer>' if attribution else ""
            parts.append(
                f'<blockquote class="doc-quote reveal" data-id="{bid}">'
                f'<span class="quote-mark">\u201c</span>'
                f'<p>{content}</p>'
                f'{footer}'
                f'</blockquote>'
            )

        elif btype == "code":
            lang    = escape(b.get("language", ""))
            content = b.get("content", "")
            # Escape for HTML but preserve whitespace
            content_esc = content.replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")
            lang_badge = f'<span class="code-lang">{lang}</span>' if lang else ""
            parts.append(
                f'<div class="doc-code reveal" data-id="{bid}">'
                f'<div class="code-header">'
                f'<span class="code-dots"><span></span><span></span><span></span></span>'
                f'{lang_badge}'
                f'<button class="code-copy" onclick="copyCode(this)" title="Copiar código">📋</button>'
                f'</div>'
                f'<pre><code>{content_esc}</code></pre>'
                f'</div>'
            )

        elif btype == "divider":
            parts.append(f'<hr class="doc-divider" data-id="{bid}">')

    content_html = "\n".join(parts)
    title_esc    = escape(title)

    # Compute reading time
    all_text = " ".join(
        b.get("content", "") for b in blocks
        if b.get("type") in ("text", "bullet", "h1", "h2", "h3", "annotation")
    )
    word_count = len(all_text.split())
    read_minutes = max(1, round(word_count / 200))
    section_count = len(headings)

    return f"""<!DOCTYPE html>
<html lang="es" data-theme="light">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title_esc}</title>
<style>
  /* ── Variables ── */
  :root {{
    --primary:#1a4a8a; --primary-dark:#0f3266; --primary-light:#e8f0fb;
    --accent:#c8973a; --accent-light:#fdf3e3;
    --border:#d0d7e3; --text:#1e2533; --muted:#6b7a99;
    --bg:#f4f6fb; --white:#ffffff;
    --radius:8px; --radius-lg:14px;
    --shadow:0 2px 10px rgba(0,0,0,.08);
    --shadow-lg:0 8px 30px rgba(0,0,0,.15);
    --toc-w:268px;
    --header-h:54px;
    --transition:.18s ease;
  }}
  [data-theme="dark"] {{
    --primary:#4a90d9; --primary-dark:#2a70b9; --primary-light:#1a2a3e;
    --accent:#e0aa50; --accent-light:#2a2010;
    --border:#2e3650; --text:#d0d8ee; --muted:#7a8aaa;
    --bg:#111827; --white:#1a2235;
    --shadow:0 2px 10px rgba(0,0,0,.4);
    --shadow-lg:0 8px 30px rgba(0,0,0,.5);
  }}

  *{{box-sizing:border-box;margin:0;padding:0}}
  html{{scroll-behavior:smooth}}
  body{{
    font-family:'Segoe UI',system-ui,-apple-system,Arial,sans-serif;
    font-size:15px; color:var(--text); background:var(--bg);
    line-height:1.7; transition:background var(--transition),color var(--transition);
  }}

  /* ── Progress bar ── */
  #progress-bar{{
    position:fixed;top:0;left:0;height:3px;width:0%;
    background:linear-gradient(90deg,var(--primary),var(--accent));
    z-index:9999;transition:width .1s linear;
    box-shadow:0 0 8px var(--accent);
  }}

  /* ── Header ── */
  header{{
    background:var(--primary);color:#fff;
    height:var(--header-h);
    padding:0 20px 0 calc(var(--toc-w) + 20px);
    position:sticky;top:0;z-index:400;
    box-shadow:0 2px 16px rgba(0,0,0,.25);
    display:flex;align-items:center;gap:12px;
  }}
  #hamburger{{
    display:none;background:none;border:none;color:#fff;
    font-size:20px;cursor:pointer;padding:4px 8px;
    border-radius:6px;flex-shrink:0;
  }}
  #hamburger:hover{{background:rgba(255,255,255,.15)}}
  #doc-title{{
    font-size:.95rem;font-weight:700;flex:1;min-width:0;
    white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
    opacity:.95;
  }}
  .header-meta{{
    font-size:11px;color:rgba(255,255,255,.6);
    white-space:nowrap;display:flex;align-items:center;gap:6px;
  }}
  .header-meta span{{
    background:rgba(255,255,255,.12);
    border-radius:12px;padding:2px 8px;
  }}

  /* ── Search ── */
  #search-wrap{{display:flex;align-items:center;gap:6px}}
  #search-box{{
    display:flex;align-items:center;
    background:rgba(255,255,255,.13);
    border:1px solid rgba(255,255,255,.2);
    border-radius:20px;padding:0 10px;
    transition:background var(--transition);
  }}
  #search-box:focus-within{{background:rgba(255,255,255,.22);border-color:rgba(255,255,255,.4)}}
  #search-input{{
    padding:6px 6px;border:none;outline:none;
    font-size:13px;width:180px;
    background:transparent;color:#fff;
  }}
  #search-input::placeholder{{color:rgba(255,255,255,.45)}}
  #search-count{{font-size:11px;color:rgba(255,255,255,.6);white-space:nowrap;min-width:60px;text-align:center}}
  .search-nav{{
    background:rgba(255,255,255,.15);border:none;color:#fff;
    width:26px;height:26px;border-radius:6px;cursor:pointer;
    font-size:11px;display:flex;align-items:center;justify-content:center;
    transition:background var(--transition);flex-shrink:0;
  }}
  .search-nav:hover{{background:rgba(255,255,255,.3)}}
  mark.hit{{
    background:#fde047;color:#1a1a00;border-radius:3px;
    padding:0 2px;font-style:normal;
  }}
  mark.hit.current{{
    background:#f97316;color:#fff;
    box-shadow:0 0 0 2px rgba(249,115,22,.4);
  }}

  /* ── Dark mode toggle ── */
  #theme-btn{{
    background:rgba(255,255,255,.15);border:none;color:#fff;
    width:32px;height:32px;border-radius:8px;cursor:pointer;
    font-size:16px;display:flex;align-items:center;justify-content:center;
    transition:background var(--transition);flex-shrink:0;
  }}
  #theme-btn:hover{{background:rgba(255,255,255,.28)}}

  /* ── Layout ── */
  .layout{{display:flex;min-height:calc(100vh - var(--header-h))}}

  /* ── TOC Sidebar ── */
  #toc{{
    width:var(--toc-w);min-width:var(--toc-w);
    background:var(--white);border-right:1px solid var(--border);
    position:sticky;top:var(--header-h);height:calc(100vh - var(--header-h));
    overflow-y:auto;display:flex;flex-direction:column;
    transition:transform var(--transition),background var(--transition);
  }}
  #toc::-webkit-scrollbar{{width:4px}}
  #toc::-webkit-scrollbar-track{{background:transparent}}
  #toc::-webkit-scrollbar-thumb{{background:var(--border);border-radius:4px}}
  .toc-header{{
    padding:14px 16px 10px;
    border-bottom:1px solid var(--border);
    display:flex;align-items:center;justify-content:space-between;
  }}
  .toc-header h2{{
    font-size:10px;font-weight:700;text-transform:uppercase;
    letter-spacing:.9px;color:var(--muted);
  }}
  .toc-stats{{font-size:10px;color:var(--muted)}}
  .toc-body{{flex:1;padding:8px 0}}
  .toc-link{{
    display:flex;align-items:baseline;gap:6px;
    color:var(--text);text-decoration:none;
    padding:5px 14px;font-size:12.5px;line-height:1.4;
    border-left:3px solid transparent;
    transition:all .15s;
  }}
  .toc-link:hover{{
    background:var(--primary-light);color:var(--primary);
    border-left-color:var(--accent);
  }}
  .toc-link.active{{
    background:var(--primary-light);color:var(--primary);
    border-left-color:var(--primary);font-weight:600;
  }}
  .toc-link .toc-num{{
    font-size:10px;color:var(--muted);flex-shrink:0;
  }}

  /* ── Main content ── */
  main{{
    flex:1;padding:36px 52px 100px;
    max-width:900px;min-width:0;
  }}

  /* ── Fade-in on scroll ── */
  .reveal{{
    opacity:0;transform:translateY(18px);
    transition:opacity .5s ease,transform .5s ease;
  }}
  .reveal.visible{{opacity:1;transform:none}}

  /* ── Headings ── */
  .heading-wrap{{position:relative;display:flex;align-items:baseline;gap:8px}}
  .anchor-btn{{
    opacity:0;background:none;border:none;cursor:pointer;
    color:var(--muted);font-size:13px;padding:0 4px;
    text-decoration:none;transition:opacity .15s,color .15s;
    flex-shrink:0;
  }}
  .heading-wrap:hover .anchor-btn{{opacity:1}}
  .anchor-btn:hover{{color:var(--primary)}}
  .anchor-copied{{color:var(--accent)!important;opacity:1!important}}
  /* Anchor sobre H1 (fondo oscuro) */
  .heading-wrap:has(.doc-h1) .anchor-btn{{color:rgba(255,255,255,.5)}}
  .heading-wrap:has(.doc-h1) .anchor-btn:hover{{color:#fff}}

  /* ══════════════════════════════════════════════════
     HEADING HIERARCHY  (level 1 → 6+)
     Cada nivel tiene indentación, tamaño y tratamiento
     visual diferente para reflejar la jerarquía del doc.
     ══════════════════════════════════════════════════ */

  /* Level 1 – Capítulo / sección principal */
  .doc-h1,.doc-heading[data-level="1"]{{
    font-size:1.65rem;font-weight:800;
    color:#fff;
    background:linear-gradient(135deg,var(--primary) 0%,var(--primary-dark) 100%);
    margin:52px 0 16px;
    padding:16px 22px;
    border-radius:var(--radius-lg);
    scroll-margin-top:calc(var(--header-h) + 12px);
    letter-spacing:-.3px;
    box-shadow:0 4px 16px rgba(26,74,138,.22);
    position:relative;overflow:hidden;
  }}
  .doc-h1::after,.doc-heading[data-level="1"]::after{{
    content:'';position:absolute;right:-10px;top:-20px;
    width:90px;height:90px;border-radius:50%;
    background:rgba(255,255,255,.07);pointer-events:none;
  }}

  /* Level 2 – Sección */
  .doc-h2,.doc-heading[data-level="2"]{{
    font-size:1.22rem;font-weight:700;color:var(--primary);
    margin:38px 0 12px;
    padding:10px 16px 10px 18px;
    background:var(--primary-light);
    border-left:5px solid var(--accent);
    border-radius:0 var(--radius) var(--radius) 0;
    scroll-margin-top:calc(var(--header-h) + 12px);
  }}

  /* Level 3 – Subsección */
  .doc-h3,.doc-heading[data-level="3"]{{
    font-size:1.05rem;font-weight:700;color:var(--text);
    margin:26px 0 8px;
    padding:0 0 6px 4px;
    border-bottom:2px dashed var(--border);
    scroll-margin-top:calc(var(--header-h) + 12px);
    display:flex;align-items:center;gap:8px;
  }}
  .doc-h3::before,.doc-heading[data-level="3"]::before{{
    content:'';display:inline-block;
    width:9px;height:9px;
    border:2px solid var(--accent);border-radius:2px;
    flex-shrink:0;transform:rotate(45deg);
  }}

  /* Level 4 – Apartado (indentado) */
  .doc-heading[data-level="4"]{{
    font-size:.98rem;font-weight:700;
    color:var(--primary);
    margin:20px 0 6px;
    padding:6px 12px 6px 16px;
    margin-left:20px;
    border-left:3px solid var(--accent);
    background:var(--accent-light);
    border-radius:0 var(--radius) var(--radius) 0;
    scroll-margin-top:calc(var(--header-h) + 12px);
  }}

  /* Level 5 – Sub-apartado */
  .doc-heading[data-level="5"]{{
    font-size:.93rem;font-weight:600;
    color:var(--muted);
    margin:16px 0 4px;
    margin-left:36px;
    padding-left:10px;
    border-left:2px solid var(--border);
    scroll-margin-top:calc(var(--header-h) + 12px);
  }}
  .doc-heading[data-level="5"]::before{{
    content:'›› ';color:var(--accent);font-weight:700;
  }}

  /* Level 6+ – Detalle */
  .doc-heading[data-level="6"],
  .doc-heading[data-level="7"],
  .doc-heading[data-level="8"],
  .doc-heading[data-level="9"]{{
    font-size:.88rem;font-weight:600;
    color:var(--muted);font-style:italic;
    margin:12px 0 4px;
    margin-left:52px;
    scroll-margin-top:calc(var(--header-h) + 12px);
  }}
  .doc-heading[data-level="6"]::before,
  .doc-heading[data-level="7"]::before,
  .doc-heading[data-level="8"]::before,
  .doc-heading[data-level="9"]::before{{
    content:'— ';color:var(--accent);
  }}
  .doc-text{{margin:8px 0;color:var(--text);line-height:1.75}}
  .doc-ul{{padding-left:0;list-style:none;margin:6px 0}}
  .doc-bullet{{
    padding:4px 0 4px 22px;position:relative;
    font-size:15px;line-height:1.65;
  }}
  .doc-bullet::before{{
    content:'';position:absolute;left:6px;top:13px;
    width:7px;height:7px;border-radius:50%;
    background:var(--accent);
  }}

  /* ── Tables ── */
  .table-wrapper{{
    overflow-x:auto;margin:20px 0;
    border-radius:var(--radius-lg);
    box-shadow:var(--shadow);
    border:1px solid var(--border);
  }}
  table{{
    width:100%;border-collapse:collapse;
    background:var(--white);font-size:13px;
  }}
  thead tr.header-row{{background:var(--primary);color:#fff}}
  thead th.sortable{{
    padding:10px 12px;text-align:left;
    font-size:11px;font-weight:600;
    text-transform:uppercase;letter-spacing:.4px;
    cursor:pointer;user-select:none;
    white-space:nowrap;
    transition:background var(--transition);
  }}
  thead th.sortable:hover{{background:var(--primary-dark)}}
  thead th.sortable .sort-icon{{margin-left:5px;opacity:.5;font-size:10px}}
  thead th.sort-asc .sort-icon::after{{content:'▲';opacity:1}}
  thead th.sort-desc .sort-icon::after{{content:'▼';opacity:1}}
  thead th.sort-asc .sort-icon,
  thead th.sort-desc .sort-icon{{opacity:1}}
  .filter-row{{background:var(--primary-light)}}
  .filter-row th{{padding:5px 8px}}
  .tbl-filter{{
    width:100%;padding:5px 8px;
    border:1px solid var(--border);
    border-radius:6px;font-size:11.5px;
    background:var(--white);color:var(--text);
    outline:none;transition:border-color var(--transition);
  }}
  .tbl-filter:focus{{border-color:var(--primary)}}
  tbody tr:nth-child(even){{background:var(--primary-light)}}
  tbody tr{{transition:background .12s}}
  tbody tr:hover{{background:var(--accent-light)}}
  tbody tr.hidden{{display:none}}
  td{{
    padding:9px 12px;border-bottom:1px solid var(--border);
    vertical-align:top;color:var(--text);
  }}
  tbody tr:last-child td{{border-bottom:none}}
  .table-info{{
    font-size:11px;color:var(--muted);
    padding:6px 12px;background:var(--primary-light);
    border-top:1px solid var(--border);
    border-radius:0 0 var(--radius-lg) var(--radius-lg);
  }}

  /* ── Images ── */
  .doc-image{{margin:24px 0;text-align:center}}
  .doc-image img{{
    max-width:100%;border-radius:var(--radius-lg);
    box-shadow:var(--shadow-lg);cursor:zoom-in;
    transition:transform .2s,box-shadow .2s;
  }}
  .doc-image img:hover{{transform:scale(1.01);box-shadow:0 12px 40px rgba(0,0,0,.2)}}
  .doc-image figcaption{{
    font-size:12px;color:var(--muted);margin-top:8px;font-style:italic;
  }}

  /* ── Lightbox ── */
  #lightbox{{
    display:none;position:fixed;inset:0;
    background:rgba(0,0,0,.88);z-index:9000;
    align-items:center;justify-content:center;
    cursor:zoom-out;
  }}
  #lightbox.open{{display:flex}}
  #lightbox img{{
    max-width:90vw;max-height:90vh;
    border-radius:var(--radius-lg);
    box-shadow:0 20px 60px rgba(0,0,0,.6);
    animation:lbIn .2s ease;
  }}
  @keyframes lbIn{{from{{opacity:0;transform:scale(.92)}}to{{opacity:1;transform:scale(1)}}}}
  #lightbox-close{{
    position:fixed;top:16px;right:20px;
    background:rgba(255,255,255,.15);border:none;color:#fff;
    width:40px;height:40px;border-radius:50%;font-size:20px;
    cursor:pointer;display:flex;align-items:center;justify-content:center;
    transition:background var(--transition);
  }}
  #lightbox-close:hover{{background:rgba(255,255,255,.3)}}

  /* ── Video ── */
  .doc-video{{margin:24px 0}}
  .video-wrapper{{
    position:relative;width:100%;padding-bottom:56.25%;/* 16:9 */
    background:#000;border-radius:var(--radius-lg);
    overflow:hidden;box-shadow:var(--shadow-lg);
  }}
  .video-wrapper>*{{
    position:absolute;top:0;left:0;width:100%;height:100%;
  }}
  .doc-video figcaption{{
    font-size:12px;color:var(--muted);text-align:center;
    margin-top:8px;font-style:italic;
  }}

  /* ── Annotations & buttons ── */
  .doc-annotation{{
    background:var(--accent-light);
    border-left:4px solid var(--accent);
    padding:12px 16px;margin:16px 0;
    border-radius:0 var(--radius) var(--radius) 0;
    font-style:italic;color:var(--text);font-size:14px;
    display:flex;gap:10px;align-items:flex-start;
  }}
  .doc-annotation::before{{content:'💬';flex-shrink:0;font-style:normal}}
  .doc-button-wrap{{margin:18px 0}}
  .doc-btn{{
    display:inline-flex;align-items:center;gap:6px;
    background:var(--primary);color:#fff;
    padding:11px 24px;border-radius:var(--radius);
    text-decoration:none;font-weight:600;font-size:14px;
    transition:background var(--transition),transform var(--transition),box-shadow var(--transition);
    box-shadow:0 2px 8px rgba(26,74,138,.3);
  }}
  .doc-btn:hover{{
    background:var(--primary-dark);transform:translateY(-2px);
    box-shadow:0 6px 16px rgba(26,74,138,.4);
  }}
  .btn-attach{{font-size:11px;opacity:.7;margin-left:4px}}

  /* ── Callouts ── */
  .doc-callout{{
    display:flex;gap:12px;align-items:flex-start;
    border-radius:var(--radius);padding:14px 18px;
    margin:16px 0;border-left:4px solid;
  }}
  .doc-callout p{{margin:0;font-size:14px;line-height:1.65}}
  .callout-icon{{font-size:18px;flex-shrink:0;margin-top:1px}}
  .doc-callout-info{{background:#e3f2fd;border-color:#1565c0;color:#0d47a1}}
  .doc-callout-info .callout-icon::before{{content:'ℹ️'}}
  .doc-callout-warning{{background:#fff3e0;border-color:#e65100;color:#bf360c}}
  .doc-callout-warning .callout-icon::before{{content:'⚠️'}}
  .doc-callout-success{{background:#e8f5e9;border-color:#2e7d32;color:#1b5e20}}
  .doc-callout-success .callout-icon::before{{content:'✅'}}
  .doc-callout-danger{{background:#ffebee;border-color:#c62828;color:#b71c1c}}
  .doc-callout-danger .callout-icon::before{{content:'🚫'}}
  [data-theme="dark"] .doc-callout-info{{background:#0d2540;color:#90caf9}}
  [data-theme="dark"] .doc-callout-warning{{background:#2a1800;color:#ffcc80}}
  [data-theme="dark"] .doc-callout-success{{background:#0a2010;color:#a5d6a7}}
  [data-theme="dark"] .doc-callout-danger{{background:#2a0a0a;color:#ef9a9a}}

  /* ── Quote ── */
  .doc-quote{{
    position:relative;margin:20px 0;
    padding:14px 20px 14px 28px;
    border-left:4px solid var(--accent);
    background:var(--accent-light);
    border-radius:0 var(--radius) var(--radius) 0;
  }}
  .doc-quote .quote-mark{{
    position:absolute;top:-10px;left:10px;
    font-size:64px;line-height:1;
    color:var(--accent);opacity:.25;
    font-family:Georgia,serif;pointer-events:none;
  }}
  .doc-quote p{{
    margin:0;font-style:italic;
    font-size:15px;line-height:1.75;color:var(--text);
  }}
  .quote-attribution{{
    margin-top:10px;font-size:13px;
    color:var(--muted);font-style:normal;
  }}

  /* ── Code ── */
  .doc-code{{
    margin:20px 0;border-radius:var(--radius-lg);
    overflow:hidden;background:#1e2733;
    box-shadow:var(--shadow-lg);
  }}
  .code-header{{
    display:flex;align-items:center;gap:8px;
    padding:8px 16px;background:#161e2b;
    border-bottom:1px solid rgba(255,255,255,.06);
  }}
  .code-dots{{display:flex;gap:5px}}
  .code-dots span{{
    width:11px;height:11px;border-radius:50%;display:block;
  }}
  .code-dots span:nth-child(1){{background:#ff5f57}}
  .code-dots span:nth-child(2){{background:#febc2e}}
  .code-dots span:nth-child(3){{background:#28c840}}
  .code-lang{{
    flex:1;text-align:center;
    font-size:11px;color:#90a4ae;
    font-family:monospace;text-transform:uppercase;letter-spacing:1px;
  }}
  .code-copy{{
    background:none;border:none;cursor:pointer;
    font-size:14px;opacity:.5;transition:opacity .15s;padding:2px 4px;
  }}
  .code-copy:hover{{opacity:1}}
  .doc-code pre{{
    margin:0;padding:18px 20px;overflow-x:auto;
    font-size:13px;line-height:1.65;
  }}
  .doc-code code{{
    font-family:'Cascadia Code','Fira Code',Consolas,monospace;
    color:#e2e8f0;white-space:pre;
  }}
  .doc-divider{{
    border:none;border-top:2px solid var(--border);
    margin:32px 0;
  }}

  /* ── Back to top ── */
  #back-top{{
    position:fixed;bottom:28px;right:28px;
    width:44px;height:44px;
    background:var(--primary);color:#fff;
    border:none;border-radius:50%;cursor:pointer;
    font-size:18px;
    display:flex;align-items:center;justify-content:center;
    box-shadow:var(--shadow-lg);
    opacity:0;pointer-events:none;
    transition:opacity var(--transition),transform var(--transition),background var(--transition);
    z-index:500;
  }}
  #back-top.visible{{opacity:1;pointer-events:auto}}
  #back-top:hover{{background:var(--primary-dark);transform:translateY(-3px)}}

  /* ── Footer ── */
  footer{{
    text-align:center;color:var(--muted);font-size:12px;
    padding:24px;border-top:1px solid var(--border);margin-top:60px;
    display:flex;flex-direction:column;gap:4px;
  }}

  /* ── Keyboard shortcut hint ── */
  .kbd{{
    display:inline-block;background:rgba(255,255,255,.15);
    border:1px solid rgba(255,255,255,.25);
    border-radius:4px;padding:1px 5px;font-size:10px;
    font-family:monospace;color:rgba(255,255,255,.7);
  }}

  /* ── Toast ── */
  #toast{{
    position:fixed;bottom:80px;left:50%;transform:translateX(-50%) translateY(10px);
    background:#1e2533;color:#fff;padding:8px 18px;
    border-radius:20px;font-size:13px;
    opacity:0;pointer-events:none;
    transition:opacity .25s,transform .25s;
    z-index:9999;box-shadow:var(--shadow-lg);
  }}
  #toast.show{{opacity:1;transform:translateX(-50%) translateY(0)}}

  /* ── Mobile ── */
  @media(max-width:768px){{
    header{{padding-left:16px}}
    #toc{{
      position:fixed;left:0;top:var(--header-h);
      height:calc(100vh - var(--header-h));
      transform:translateX(-100%);z-index:300;
      box-shadow:var(--shadow-lg);
    }}
    #toc.open{{transform:translateX(0)}}
    #hamburger{{display:flex}}
    .header-meta{{display:none}}
    main{{padding:20px 16px 80px}}
    #search-input{{width:120px}}
    .doc-h1{{font-size:1.3rem;padding:12px 16px}}
    .doc-h2{{font-size:1.05rem}}
    .doc-h3{{font-size:.95rem}}
  }}

  @media print{{
    #progress-bar,header,#toc,#back-top,#lightbox,#toast{{display:none!important}}
    main{{padding:0;max-width:100%}}
    .reveal{{opacity:1;transform:none}}
    .doc-h1,.doc-h2,.doc-h3{{break-after:avoid}}
    .table-wrapper{{box-shadow:none;border:1px solid #ccc}}
  }}
</style>
</head>
<body>

<div id="progress-bar"></div>

<!-- Lightbox -->
<div id="lightbox" role="dialog" aria-modal="true">
  <button id="lightbox-close" aria-label="Cerrar">✕</button>
  <img id="lightbox-img" src="" alt="">
</div>

<!-- Toast -->
<div id="toast"></div>

<header>
  <button id="hamburger" aria-label="Abrir menú">☰</button>
  <span id="doc-title">📄 {title_esc}</span>
  <div class="header-meta">
    <span>⏱ {read_minutes} min lectura</span>
    <span>📑 {section_count} secciones</span>
  </div>
  <div id="search-wrap">
    <div id="search-box">
      <span style="color:rgba(255,255,255,.5);font-size:13px">🔍</span>
      <input id="search-input" type="search" placeholder="Buscar… " autocomplete="off" spellcheck="false">
    </div>
    <span id="search-count"></span>
    <button class="search-nav" id="prev-hit" title="Anterior (Shift+Enter)">▲</button>
    <button class="search-nav" id="next-hit" title="Siguiente (Enter)">▼</button>
  </div>
  <button id="theme-btn" title="Alternar modo oscuro" aria-label="Modo oscuro">🌙</button>
</header>

<div class="layout">
  <nav id="toc" aria-label="Tabla de contenidos">
    <div class="toc-header">
      <h2>Contenido</h2>
      <span class="toc-stats">{section_count} secciones</span>
    </div>
    <div class="toc-body">
      {toc_html}
    </div>
  </nav>

  <main id="doc-main">
    {content_html}
    <footer>
      <span>Generado automáticamente · {title_esc}</span>
      <span style="color:var(--muted);font-size:11px">{word_count:,} palabras · {read_minutes} min de lectura</span>
    </footer>
  </main>
</div>

<button id="back-top" aria-label="Volver arriba" title="Volver arriba">↑</button>

<script>
// ── Theme ─────────────────────────────────────────────────────────────────────
const html = document.documentElement;
const themeBtn = document.getElementById('theme-btn');
const savedTheme = localStorage.getItem('de-theme') || 'light';
html.setAttribute('data-theme', savedTheme);
themeBtn.textContent = savedTheme === 'dark' ? '☀️' : '🌙';
themeBtn.addEventListener('click', () => {{
  const next = html.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
  html.setAttribute('data-theme', next);
  localStorage.setItem('de-theme', next);
  themeBtn.textContent = next === 'dark' ? '☀️' : '🌙';
}});

// ── Toast ─────────────────────────────────────────────────────────────────────
function showToast(msg, ms=2000) {{
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), ms);
}}

// ── Progress bar ─────────────────────────────────────────────────────────────
const bar = document.getElementById('progress-bar');
const backTop = document.getElementById('back-top');
window.addEventListener('scroll', () => {{
  const scrolled = window.scrollY;
  const total = document.body.scrollHeight - window.innerHeight;
  bar.style.width = (total > 0 ? (scrolled / total) * 100 : 0) + '%';
  backTop.classList.toggle('visible', scrolled > 400);
}}, {{passive:true}});
backTop.addEventListener('click', () => window.scrollTo({{top:0,behavior:'smooth'}}));

// ── Mobile hamburger ─────────────────────────────────────────────────────────
const toc = document.getElementById('toc');
document.getElementById('hamburger').addEventListener('click', () => {{
  toc.classList.toggle('open');
}});
document.addEventListener('click', e => {{
  if (!toc.contains(e.target) && e.target.id !== 'hamburger') {{
    toc.classList.remove('open');
  }}
}});

// ── TOC active highlight ─────────────────────────────────────────────────────
const tocLinks = document.querySelectorAll('.toc-link');
const docHeadings = document.querySelectorAll('.doc-h1,.doc-h2,.doc-h3');

const tocObserver = new IntersectionObserver((entries) => {{
  entries.forEach(entry => {{
    if (entry.isIntersecting) {{
      tocLinks.forEach(a => a.classList.remove('active'));
      const active = document.querySelector(`.toc-link[href="#${{entry.target.id}}"]`);
      if (active) {{
        active.classList.add('active');
        active.scrollIntoView({{block:'nearest',behavior:'smooth'}});
      }}
    }}
  }});
}}, {{rootMargin:`-${{54}}px 0px -75% 0px`}});
docHeadings.forEach(h => {{ if (h.id) tocObserver.observe(h); }});

// ── Anchor copy links ────────────────────────────────────────────────────────
document.querySelectorAll('.anchor-btn').forEach(btn => {{
  btn.addEventListener('click', (e) => {{
    e.preventDefault();
    const url = location.href.split('#')[0] + btn.getAttribute('href');
    navigator.clipboard.writeText(url).then(() => {{
      btn.classList.add('anchor-copied');
      showToast('🔗 Enlace copiado');
      setTimeout(() => btn.classList.remove('anchor-copied'), 1500);
    }});
  }});
}});

// ── Scroll reveal ─────────────────────────────────────────────────────────────
const revealObs = new IntersectionObserver((entries) => {{
  entries.forEach(e => {{
    if (e.isIntersecting) {{
      e.target.classList.add('visible');
      revealObs.unobserve(e.target);
    }}
  }});
}}, {{threshold:.08}});
document.querySelectorAll('.reveal').forEach(el => revealObs.observe(el));

// ── Full-text search ─────────────────────────────────────────────────────────
let hits = [], hitIdx = 0;

function clearSearch() {{
  document.querySelectorAll('mark.hit').forEach(m => {{
    const parent = m.parentNode;
    parent.replaceChild(document.createTextNode(m.textContent), m);
    parent.normalize();
  }});
  hits = []; hitIdx = 0;
  document.getElementById('search-count').textContent = '';
}}

function doSearch(term) {{
  clearSearch();
  if (!term || term.length < 2) return;
  const main = document.getElementById('doc-main');
  const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
  const textNodes = [];
  let node;
  while ((node = walker.nextNode())) {{
    const tag = node.parentElement.tagName;
    if (node.nodeValue.trim() && !['SCRIPT','STYLE','INPUT'].includes(tag))
      textNodes.push(node);
  }}
  const re = new RegExp(term.replace(/[.*+?^${{}}()|[\\]\\\\]/g,'\\\\$&'),'gi');
  textNodes.forEach(tn => {{
    const val = tn.nodeValue;
    if (!re.test(val)) return;
    re.lastIndex = 0;
    const frag = document.createDocumentFragment();
    let last = 0, m;
    while ((m = re.exec(val)) !== null) {{
      frag.appendChild(document.createTextNode(val.slice(last, m.index)));
      const mark = document.createElement('mark');
      mark.className = 'hit';
      mark.textContent = m[0];
      frag.appendChild(mark);
      last = m.index + m[0].length;
    }}
    frag.appendChild(document.createTextNode(val.slice(last)));
    tn.parentNode.replaceChild(frag, tn);
  }});
  hits = Array.from(document.querySelectorAll('mark.hit'));
  document.getElementById('search-count').textContent =
    hits.length ? `1 / ${{hits.length}}` : 'Sin resultados';
  if (hits.length) jumpTo(0);
}}

function jumpTo(idx) {{
  if (!hits.length) return;
  hits[hitIdx]?.classList.remove('current');
  hitIdx = (idx + hits.length) % hits.length;
  hits[hitIdx].classList.add('current');
  hits[hitIdx].scrollIntoView({{block:'center',behavior:'smooth'}});
  document.getElementById('search-count').textContent = `${{hitIdx+1}} / ${{hits.length}}`;
}}

let searchTimer;
const searchInput = document.getElementById('search-input');
searchInput.addEventListener('input', e => {{
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => doSearch(e.target.value.trim()), 280);
}});
document.getElementById('prev-hit').addEventListener('click', () => jumpTo(hitIdx - 1));
document.getElementById('next-hit').addEventListener('click', () => jumpTo(hitIdx + 1));
searchInput.addEventListener('keydown', e => {{
  if (e.key === 'Enter') {{ e.preventDefault(); jumpTo(e.shiftKey ? hitIdx-1 : hitIdx+1); }}
  if (e.key === 'Escape') {{ searchInput.value=''; clearSearch(); }}
}});

// Ctrl+K / Cmd+K opens search
document.addEventListener('keydown', e => {{
  if ((e.ctrlKey || e.metaKey) && e.key === 'k') {{
    e.preventDefault();
    searchInput.focus();
    searchInput.select();
  }}
}});

// ── Table filters + sorting ───────────────────────────────────────────────────
document.querySelectorAll('.tbl-filter').forEach(input => {{
  input.addEventListener('input', () => applyFilters(input.dataset.table));
}});

function applyFilters(tid) {{
  const table = document.getElementById(tid);
  if (!table) return;
  const filters = {{}};
  table.querySelectorAll('.tbl-filter').forEach(f => {{
    filters[parseInt(f.dataset.col)] = f.value.trim().toLowerCase();
  }});
  let visible = 0;
  table.querySelectorAll('tbody tr').forEach(row => {{
    const cells = row.querySelectorAll('td');
    const show = Object.entries(filters).every(([c, term]) => {{
      if (!term) return true;
      const cell = cells[parseInt(c)];
      return cell && cell.textContent.toLowerCase().includes(term);
    }});
    row.classList.toggle('hidden', !show);
    if (show) visible++;
  }});
  const info = table.closest('.table-wrapper')?.querySelector('.table-info');
  if (info) {{
    const total = table.querySelectorAll('tbody tr').length;
    info.textContent = visible < total ? `Mostrando ${{visible}} de ${{total}} filas` : `${{total}} filas`;
  }}
}}

// Column sorting
document.querySelectorAll('th.sortable').forEach(th => {{
  th.addEventListener('click', () => {{
    const table = th.closest('table');
    const col = parseInt(th.dataset.col);
    const asc = !th.classList.contains('sort-asc');
    // Reset others
    table.querySelectorAll('th.sortable').forEach(t => t.classList.remove('sort-asc','sort-desc'));
    th.classList.add(asc ? 'sort-asc' : 'sort-desc');
    const tbody = table.querySelector('tbody');
    const rows = Array.from(tbody.querySelectorAll('tr'));
    rows.sort((a, b) => {{
      const av = a.querySelectorAll('td')[col]?.textContent.trim() || '';
      const bv = b.querySelectorAll('td')[col]?.textContent.trim() || '';
      const an = parseFloat(av), bn = parseFloat(bv);
      if (!isNaN(an) && !isNaN(bn)) return asc ? an - bn : bn - an;
      return asc ? av.localeCompare(bv,'es') : bv.localeCompare(av,'es');
    }});
    rows.forEach(r => tbody.appendChild(r));
  }});
}});

// ── Code copy ────────────────────────────────────────────────────────────────
function copyCode(btn) {{
  const code = btn.closest('.doc-code').querySelector('code');
  navigator.clipboard.writeText(code.textContent).then(() => {{
    btn.textContent = '✅';
    showToast('📋 Código copiado');
    setTimeout(() => btn.textContent = '📋', 2000);
  }});
}}

// ── Lightbox ─────────────────────────────────────────────────────────────────
const lightbox = document.getElementById('lightbox');
const lightboxImg = document.getElementById('lightbox-img');
document.querySelectorAll('.doc-image img').forEach(img => {{
  img.addEventListener('click', () => {{
    lightboxImg.src = img.src;
    lightboxImg.alt = img.alt;
    lightbox.classList.add('open');
    document.body.style.overflow = 'hidden';
  }});
}});
function closeLightbox() {{
  lightbox.classList.remove('open');
  document.body.style.overflow = '';
}}
document.getElementById('lightbox-close').addEventListener('click', closeLightbox);
lightbox.addEventListener('click', e => {{ if (e.target === lightbox) closeLightbox(); }});
document.addEventListener('keydown', e => {{ if (e.key === 'Escape') closeLightbox(); }});
</script>
</body>
</html>"""


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
