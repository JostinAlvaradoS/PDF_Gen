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

    # Auto-detect guide mode (any `step` block triggers it)
    is_guide = any(b.get("type") == "step" for b in blocks)
    if is_guide:
        html = _build_guide_html(blocks, image_map, video_map, title)
    else:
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


# ── Guide block renderer (shared helper) ──────────────────────────────────────
def _render_guide_block(b: dict, image_map: dict, video_map: dict) -> str:
    def esc(s): return (s or "").replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")
    btype   = b.get("type","text")
    bid     = b.get("id","")
    content = esc(b.get("content",""))

    if btype in ("h1","h2","h3"):
        sizes = {"h1":"1.5rem","h2":"1.15rem","h3":"1rem"}
        return f'<{btype} class="g-{btype}">{content}</{btype}>'

    if btype == "text":
        return f'<p class="g-text">{content.replace(chr(10),"<br>")}</p>'

    if btype == "bullet":
        return f'<ul class="g-ul"><li>{content}</li></ul>'

    if btype == "image":
        src = image_map.get(bid, b.get("content",""))
        alt = esc(b.get("filename","imagen"))
        return (f'<figure class="g-image">'
                f'<img src="{src}" alt="{alt}" loading="lazy">'
                f'{"<figcaption>" + alt + "</figcaption>" if alt else ""}'
                f'</figure>')

    if btype == "video":
        src      = video_map.get(bid) or b.get("src","")
        caption  = esc(b.get("caption",""))
        is_file  = b.get("srcType") == "file" or src.startswith("data:")
        if is_file:
            media = f'<video controls src="{src}" style="width:100%;height:100%"></video>'
        else:
            embed = src
            yt = re.search(r"(?:youtube\.com/watch\?v=|youtu\.be/)([^&?/]+)", src)
            if yt: embed = f"https://www.youtube.com/embed/{yt.group(1)}"
            vm = re.search(r"vimeo\.com/(\d+)", src)
            if vm: embed = f"https://player.vimeo.com/video/{vm.group(1)}"
            media = (f'<iframe src="{embed}" frameborder="0" allowfullscreen '
                     f'style="width:100%;height:100%"></iframe>')
        cap = f"<figcaption>{caption}</figcaption>" if caption else ""
        return (f'<figure class="g-video">'
                f'<div class="g-video-wrap">{media}</div>{cap}</figure>')

    if btype == "table":
        headers = b.get("headers", [])
        rows    = b.get("rows", [])

        # 2-column → comparador (click to reveal second column)
        if len(headers) == 2 and rows:
            hd_a = esc(headers[0])
            hd_b = esc(headers[1])
            rows_html = ""
            for row in rows:
                if len(row) >= 2:
                    rows_html += (
                        f'<div class="comp-row" onclick="this.classList.toggle(\'revealed\')">'
                        f'<div class="comp-a">{esc(row[0])}</div>'
                        f'<div class="comp-b">'
                        f'<span class="comp-veil">toca para revelar ↓</span>'
                        f'<span class="comp-val">{esc(row[1])}</span>'
                        f'</div></div>'
                    )
            return (
                f'<div class="comparador">'
                f'<div class="comp-label">👆 Toca cada fila para revelar</div>'
                f'<div class="comp-hdr">'
                f'<div class="comp-a"><b>{hd_a}</b></div>'
                f'<div class="comp-b"><b>{hd_b}</b></div>'
                f'</div>'
                f'<div class="comp-body">{rows_html}</div>'
                f'</div>'
            )

        # Multi-column → highlighted rows on click
        thead = "".join(f"<th>{esc(h)}</th>" for h in headers)
        tbody = "".join(
            f'<tr class="g-tr" onclick="this.classList.toggle(\'g-tr-hl\')">'
            + "".join(f"<td>{esc(c)}</td>" for c in row)
            + "</tr>"
            for row in rows
        )
        return (
            f'<div class="g-table-wrap">'
            f'<table><thead><tr>{thead}</tr></thead><tbody>{tbody}</tbody></table>'
            f'</div>'
        )

    if btype == "annotation":
        return f'<div class="g-annotation">{content}</div>'

    if btype == "callout":
        variant = b.get("variant","info")
        icons   = {"info":"ℹ️","warning":"⚠️","success":"✅","danger":"🚫"}
        return (f'<div class="g-callout g-callout-{variant}">'
                f'<span class="g-callout-icon">{icons.get(variant,"ℹ️")}</span>'
                f'<p>{content}</p></div>')

    if btype == "quote":
        attr   = esc(b.get("attribution",""))
        footer = f'<footer class="g-quote-attr">— {attr}</footer>' if attr else ""
        return (f'<blockquote class="g-quote">'
                f'<span class="g-qmark">\u201c</span>'
                f'<p>{content}</p>{footer}</blockquote>')

    if btype == "code":
        lang     = esc(b.get("language",""))
        code_esc = b.get("content","").replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")
        lang_lbl = f'<span class="g-code-lang">{lang}</span>' if lang else ""
        return (f'<div class="g-code">'
                f'<div class="g-code-hdr">'
                f'<span class="g-dots"><span></span><span></span><span></span></span>'
                f'{lang_lbl}<button onclick="copyCode(this)" class="g-copy-btn">📋</button>'
                f'</div><pre><code>{code_esc}</code></pre></div>')

    if btype == "button":
        label     = esc(b.get("label","Botón"))
        href      = b.get("href","#")
        required  = b.get("required", False)
        href_type = b.get("hrefType","url")
        dl        = " download" if href_type == "file" else ""
        icon      = "📎" if href_type == "file" else "↗"
        req_attr  = f' data-reqid="{bid}" onclick="markDone(this)"' if required else ""
        req_cls   = " g-btn-req" if required else ""
        req_badge = '<span class="g-req-badge">Requerido</span>' if required else ""
        return (f'<div class="g-btn-wrap">'
                f'<a class="g-btn{req_cls}" id="reqbtn-{bid}" href="{href}"{dl}{req_attr}>'
                f'{icon} {label}{req_badge}</a></div>')

    if btype == "flipcards":
        cards = b.get("cards", [])
        title = esc(b.get("title","Tarjetas"))
        card_html = "".join(
            f'<div class="fc-card" tabindex="0">'
            f'<div class="fc-inner">'
            f'<div class="fc-front">{esc(c.get("front",""))}<span class="fc-hint">toca ↺</span></div>'
            f'<div class="fc-back">{esc(c.get("back",""))}</div>'
            f'</div></div>'
            for c in cards
        )
        return (
            f'<div class="fc-wrap">'
            f'<div class="fc-label">✨ Tarjetas interactivas</div>'
            f'<div class="fc-title">{title}</div>'
            f'<div class="fc-grid">{card_html}</div>'
            f'<div class="fc-counter">0 / {len(cards)} tarjetas vistas</div>'
            f'</div>'
        )

    if btype == "stepcards":
        cards = b.get("cards", [])
        bid2  = b.get("id","x").replace("-","")[:8]
        cards_html = "".join(
            f'<div class="sc-card">'
            f'<div class="sc-num">Paso {i+1} de {len(cards)}</div>'
            f'<div class="sc-text">{esc(c.get("content",""))}</div>'
            f'</div>'
            for i, c in enumerate(cards)
        )
        dots_html = "".join('<span class="sc-dot"></span>' for _ in cards)
        return (
            f'<div class="sc-wrap">'
            f'<div class="sc-label">▶ Pasos interactivos</div>'
            f'<div class="sc-track">{cards_html}</div>'
            f'<div class="sc-nav">'
            f'<button class="sc-btn sc-btn-prev">← Anterior</button>'
            f'<div class="sc-dots">{dots_html}</div>'
            f'<button class="sc-btn sc-btn-next">Siguiente →</button>'
            f'</div></div>'
        )

    if btype == "revealcards":
        cards = b.get("cards", [])
        items = "".join(
            f'<div class="rc-item">'
            f'<div class="rc-header"><span class="rc-icon">{i+1}</span>'
            f'<span>{esc(c.get("content","")[:70])}{"…" if len(c.get("content",""))>70 else ""}</span>'
            f'<span class="rc-chevron">▼</span></div>'
            f'<div class="rc-body">{esc(c.get("content",""))}</div>'
            f'</div>'
            for i, c in enumerate(cards)
        )
        return (
            f'<div class="rc-wrap">'
            f'<div class="rc-label">👆 Lista interactiva</div>'
            f'<div class="rc-grid">{items}</div>'
            f'</div>'
        )

    if btype == "divider":
        return '<hr class="g-divider">'

    return ""


# ── Checklist renderer ─────────────────────────────────────────────────────────
def _render_checklist(bullet_blocks: list) -> str:
    def esc(s): return (s or "").replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")
    if not bullet_blocks:
        return ""
    uid   = (bullet_blocks[0].get("id") or "x").replace("-","")[:8]
    n     = len(bullet_blocks)
    items = ""
    for b in bullet_blocks:
        txt    = esc(b.get("content",""))
        bid2   = (b.get("id") or "x").replace("-","")[:6]
        items += (
            f'<label class="cl-item" for="cl-{bid2}">'
            f'<input type="checkbox" id="cl-{bid2}" class="cl-chk" onchange="clUpdate(this)">'
            f'<span class="cl-box"></span>'
            f'<span class="cl-text">{txt}</span>'
            f'</label>'
        )
    return (
        f'<div class="checklist" data-uid="{uid}">'
        f'<div class="cl-head">'
        f'<span class="cl-title">✅ Lista de repaso</span>'
        f'<span class="cl-score" id="clsc-{uid}">0/{n}</span>'
        f'</div>'
        f'<div class="cl-barwrap"><div class="cl-bar" id="clbar-{uid}"></div></div>'
        f'<div class="cl-items">{items}</div>'
        f'</div>'
    )


# ── Guide HTML Generator ───────────────────────────────────────────────────────
def _build_guide_html(blocks: list, image_map: dict, video_map: dict, title: str) -> str:
    def esc(s): return (s or "").replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")

    # ── Split blocks into phases at each `step` block ─────────────────────────
    phases: list[dict] = []
    current: dict = {"step": None, "blocks": []}
    step_num = 0

    for b in blocks:
        if b.get("type") == "step":
            if current["blocks"] or current["step"]:
                phases.append(current)
            step_num += 1
            current = {"step": {**b, "stepNum": step_num}, "blocks": []}
        else:
            current["blocks"].append(b)
    if current["blocks"] or current["step"]:
        phases.append(current)

    phases = [p for p in phases if p["step"] is not None or p["blocks"]]
    total  = len(phases)
    title_esc = esc(title)

    COLORS = ["#1565C0","#43A047","#FB8C00","#9C27B0","#E91E63","#00ACC1","#F44336","#FF5722"]
    ICONS  = ["📚","📝","🎯","💡","🔍","⚡","🌟","🏆","🎓","💼"]

    # ── Sidebar module list ────────────────────────────────────────────────────
    sidebar_items = ""
    for i, p in enumerate(phases):
        lbl   = esc(p["step"]["title"] if p["step"] else title_esc)
        color = COLORS[i % len(COLORS)]
        icon  = ICONS[i % len(ICONS)]
        sidebar_items += (
            f'<button class="sb-item" id="sb-{i}" onclick="goTo({i})">'
            f'<span class="sb-num" style="background:{color}">{i+1}</span>'
            f'<span class="sb-lbl">{lbl}</span>'
            f'</button>'
        )

    # ── Mapa grid for portada ─────────────────────────────────────────────────
    mapa = ""
    for i, p in enumerate(phases):
        icon  = ICONS[i % len(ICONS)]
        lbl   = esc(p["step"]["title"] if p["step"] else title_esc)
        color = COLORS[i % len(COLORS)]
        short = (lbl[:26] + "…") if len(lbl) > 26 else lbl
        mapa += (
            f'<div class="mapa-modulo" onclick="startGuide({i})">'
            f'<span class="icono">{icon}</span>'
            f'<div class="num" style="color:{color}">M{i+1}</div>'
            f'<div class="nom">{short}</div>'
            f'</div>'
        )

    # ── Build each phase HTML ─────────────────────────────────────────────────
    phases_html = ""
    for i, p in enumerate(phases):
        si   = p["step"]
        cb   = p["blocks"]
        col  = COLORS[i % len(COLORS)]
        icon = ICONS[i % len(ICONS)]

        req_ids  = [b["id"] for b in cb if b.get("type") == "button" and b.get("required")]
        req_attr = f' data-requires=\'{json.dumps(req_ids)}\'' if req_ids else ""

        num_lbl     = str(si["stepNum"]) if si else icon
        phase_title = esc(si.get("title", "Módulo") if si else title)
        phase_desc  = esc(si.get("description", "") if si else "")
        sub_txt     = phase_desc if phase_desc else f"Módulo {i+1} de {total}"
        sub_html    = f'<div class="modulo-sub">{sub_txt}</div>'

        # Grid-aware rendering: wide blocks span both columns, rest fills naturally
        FULL_TYPES = {"h1","h2","h3","table","video","divider","image","code","quote"}
        grid_parts = []
        for b in cb:
            btype    = b.get("type", "text")
            rendered = _render_guide_block(b, image_map, video_map)
            if not rendered:
                continue
            if btype in FULL_TYPES or (btype == "text" and len(b.get("content","")) > 220):
                cls = "g-full"
            else:
                cls = "g-half"
            grid_parts.append(f'<div class="{cls}">{rendered}</div>')
        body_html = f'<div class="phase-grid">{"".join(grid_parts)}</div>'

        prev_btn = (
            f'<button class="fase-nav-btn fase-prev" onclick="goTo({i-1})">← Anterior</button>'
        ) if i > 0 else '<div></div>'

        if i < total - 1:
            next_btn = (
                f'<button class="fase-nav-btn fase-next" id="next-{i}"{req_attr} '
                f'onclick="goTo({i+1})">Siguiente →</button>'
            )
        else:
            next_btn = (
                f'<button class="fase-nav-btn fase-finish" onclick="showFinish()">'
                f'🏆 ¡Completar!</button>'
            )

        hidden_attr = ' style="display:none"' if i > 0 else ""
        phases_html += (
            f'<div class="phase" id="phase-{i}"{hidden_attr}>'
            f'<div class="modulo-card">'
            f'<div class="modulo-header" style="background:linear-gradient(135deg,{col},{col}cc)">'
            f'<div class="modulo-num-badge">{num_lbl}</div>'
            f'<div class="modulo-titulo-wrap">'
            f'<div class="modulo-titulo">{phase_title}</div>'
            f'{sub_html}</div></div>'
            f'<div class="modulo-body">{body_html}</div>'
            f'</div>'
            f'<div class="phase-nav">{prev_btn}{next_btn}</div>'
            f'</div>'
        )

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>{title_esc}</title>
<link href="https://fonts.googleapis.com/css2?family=Fredoka+One&family=Nunito:wght@400;600;700;800&display=swap" rel="stylesheet">
<style>
:root{{
  --azul:#1565C0;--azul-claro:#1E88E5;--azul-oscuro:#0D47A1;
  --verde:#43A047;--verde-claro:#66BB6A;
  --amarillo:#FFD600;--naranja:#FB8C00;
  --gris:#F5F5F5;--gris2:#E8EAF6;--texto:#1A237E;
  --sombra:0 4px 20px rgba(21,101,192,0.18);
  --sb-w:240px;
}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:'Nunito',sans-serif;background:#f0f4fb;color:var(--texto);overflow:hidden;height:100vh}}
h1,h2,h3{{font-family:'Fredoka One',cursive}}

/* PORTADA (full-screen overlay) */
.portada{{position:fixed;inset:0;z-index:999;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:40px 20px;text-align:center;overflow:hidden}}
.portada-bg{{position:absolute;inset:0;background:linear-gradient(160deg,#0D47A1 0%,#1565C0 40%,#1976D2 70%,#0288D1 100%)}}
.estrellas{{position:absolute;inset:0;pointer-events:none}}
.estrella{{position:absolute;background:#fff;border-radius:50%;opacity:0.6;animation:parpadeo 2s infinite}}
@keyframes parpadeo{{0%,100%{{opacity:0.2}}50%{{opacity:1}}}}
.portada-content{{position:relative;z-index:2;max-width:860px;width:100%}}
.badge-guia{{display:inline-block;background:rgba(255,214,0,0.2);border:2px solid var(--amarillo);border-radius:30px;color:var(--amarillo);font-weight:800;font-size:0.82rem;padding:6px 20px;margin-bottom:18px;letter-spacing:1px}}
.titulo-portada{{font-family:'Fredoka One',cursive;font-size:clamp(1.8rem,5vw,3rem);color:#fff;line-height:1.15;margin-bottom:12px;text-shadow:3px 3px 0 rgba(0,0,0,0.3)}}
.subtitulo-portada{{color:rgba(255,255,255,0.85);font-size:0.95rem;margin-bottom:28px;font-weight:600;max-width:560px;margin-inline:auto}}
.btn-empezar{{background:var(--amarillo);color:var(--azul-oscuro);border:none;border-radius:50px;padding:14px 40px;font-size:1.1rem;font-family:'Fredoka One',cursive;cursor:pointer;box-shadow:0 6px 24px rgba(255,214,0,0.4);transition:all 0.25s;display:inline-flex;align-items:center;gap:10px}}
.btn-empezar:hover{{transform:translateY(-3px) scale(1.04)}}
.mapa-section{{background:rgba(255,255,255,0.1);border:1.5px solid rgba(255,255,255,0.2);border-radius:20px;padding:18px;margin-top:26px}}
.mapa-titulo{{color:var(--amarillo);font-family:'Fredoka One',cursive;font-size:1rem;margin-bottom:12px}}
.mapa-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(90px,1fr));gap:8px}}
.mapa-modulo{{background:rgba(255,255,255,0.1);border:1.5px solid rgba(255,255,255,0.2);border-radius:12px;padding:10px 6px;cursor:pointer;transition:all 0.2s;text-align:center}}
.mapa-modulo:hover{{background:rgba(255,214,0,0.25);border-color:var(--amarillo);transform:translateY(-2px)}}
.mapa-modulo .icono{{font-size:1.5rem;display:block;margin-bottom:3px}}
.mapa-modulo .num{{font-family:'Fredoka One',cursive;font-size:0.8rem;margin-bottom:2px}}
.mapa-modulo .nom{{color:#fff;font-size:0.58rem;font-weight:700;line-height:1.2}}

/* GUIDE LAYOUT */
.guide-layout{{display:none;height:100vh;overflow:hidden}}
.guide-layout.visible{{display:flex}}

/* SIDEBAR */
.guide-sidebar{{
  width:var(--sb-w);flex-shrink:0;
  background:var(--azul-oscuro);
  display:flex;flex-direction:column;
  overflow:hidden;
}}
.sb-header{{padding:18px 16px 14px;border-bottom:1px solid rgba(255,255,255,0.1)}}
.sb-logo{{font-family:'Fredoka One',cursive;color:var(--amarillo);font-size:1rem;line-height:1.3;display:block}}
.sb-subtitle{{color:rgba(255,255,255,0.5);font-size:0.68rem;font-weight:700;margin-top:2px}}
.sb-modules{{flex:1;overflow-y:auto;padding:10px 8px;scrollbar-width:thin;scrollbar-color:rgba(255,255,255,0.2) transparent}}
.sb-modules::-webkit-scrollbar{{width:4px}}
.sb-modules::-webkit-scrollbar-thumb{{background:rgba(255,255,255,0.2);border-radius:2px}}
.sb-item{{
  display:flex;align-items:center;gap:10px;
  width:100%;border:none;background:transparent;
  color:rgba(255,255,255,0.65);padding:8px 8px;border-radius:10px;
  cursor:pointer;text-align:left;transition:all 0.2s;margin-bottom:2px;
  font-family:'Nunito',sans-serif;font-size:0.78rem;font-weight:700;
}}
.sb-item:hover{{background:rgba(255,255,255,0.1);color:#fff}}
.sb-item.active{{background:rgba(255,255,255,0.15);color:#fff}}
.sb-item.done .sb-num{{background:var(--verde)!important}}
.sb-num{{
  width:26px;height:26px;border-radius:50%;
  display:flex;align-items:center;justify-content:center;
  font-family:'Fredoka One',cursive;font-size:0.8rem;color:#fff;
  flex-shrink:0;transition:background 0.3s;
}}
.sb-lbl{{flex:1;line-height:1.3;white-space:normal}}
.sb-footer{{padding:14px 16px;border-top:1px solid rgba(255,255,255,0.1)}}
.sb-xp-label{{color:rgba(255,255,255,0.5);font-size:0.68rem;font-weight:800;text-transform:uppercase;letter-spacing:0.5px;margin-bottom:6px;display:flex;justify-content:space-between}}
.sb-xp-wrap{{height:8px;background:rgba(255,255,255,0.15);border-radius:4px;overflow:hidden}}
.sb-xp-bar{{height:100%;background:linear-gradient(90deg,var(--amarillo),var(--naranja));border-radius:4px;width:0%;transition:width 0.5s ease}}

/* MAIN CONTENT AREA */
.guide-main{{flex:1;overflow-y:auto;display:flex;flex-direction:column}}

/* PHASE */
@keyframes fadeSlide{{from{{opacity:0;transform:translateY(12px)}}to{{opacity:1;transform:translateY(0)}}}}
.phase{{min-height:100%;display:flex;flex-direction:column;animation:fadeSlide 0.35s ease}}
.modulo-header{{
  padding:22px 32px;display:flex;align-items:center;gap:18px;
  flex-shrink:0;
}}
.modulo-num-badge{{
  min-width:56px;height:56px;border-radius:50%;
  background:rgba(255,255,255,0.25);border:2.5px solid rgba(255,255,255,0.45);
  color:#fff;font-family:'Fredoka One',cursive;font-size:1.4rem;
  display:flex;align-items:center;justify-content:center;flex-shrink:0;
}}
.modulo-titulo{{font-family:'Fredoka One',cursive;font-size:1.6rem;color:#fff}}
.modulo-sub{{font-size:0.82rem;color:rgba(255,255,255,0.8);font-weight:600;margin-top:3px}}

/* CONTENT GRID */
.phase-grid{{
  flex:1;
  display:grid;
  grid-template-columns:1fr 1fr;
  gap:18px;
  padding:24px 32px;
  align-items:start;
  background:#f0f4fb;
}}
.g-full{{grid-column:1 / -1}}
.g-half{{}}

/* NAV */
.phase-nav{{
  display:flex;justify-content:space-between;align-items:center;
  padding:16px 32px 20px;background:#f0f4fb;border-top:1px solid #e0e7f0;
  flex-shrink:0;
}}
.fase-nav-btn{{border:none;border-radius:25px;padding:10px 28px;font-size:0.9rem;font-family:'Fredoka One',cursive;cursor:pointer;transition:all 0.2s}}
.fase-prev{{background:var(--gris2);color:var(--azul-oscuro)}}
.fase-prev:hover{{background:#dde3f0}}
.fase-next{{background:var(--amarillo);color:var(--azul-oscuro);box-shadow:0 4px 16px rgba(255,214,0,0.4)}}
.fase-next:hover{{transform:translateY(-2px);box-shadow:0 6px 20px rgba(255,214,0,0.5)}}
.fase-next:disabled{{background:#e0e0e0;color:#aaa;box-shadow:none;cursor:not-allowed;transform:none}}
.fase-finish{{background:var(--verde);color:#fff;box-shadow:0 4px 16px rgba(67,160,71,0.4)}}
.fase-finish:hover{{background:var(--verde-claro);transform:translateY(-2px)}}
.lock-hint{{font-size:0.76rem;color:var(--naranja);font-weight:700}}

/* CONTENT BLOCK STYLES */
.g-h1{{font-family:'Fredoka One',cursive;font-size:1.6rem;color:var(--azul-oscuro);border-bottom:3px solid var(--amarillo);padding-bottom:6px}}
.g-h2{{font-family:'Fredoka One',cursive;font-size:1.2rem;color:var(--azul);background:var(--gris2);padding:9px 16px;border-left:4px solid var(--azul);border-radius:0 10px 10px 0}}
.g-h3{{font-family:'Fredoka One',cursive;font-size:1rem;color:var(--azul-oscuro)}}
.g-text{{font-size:0.93rem;line-height:1.8;color:var(--texto)}}
.g-ul{{padding-left:0;list-style:none;background:#fff;border-radius:12px;padding:12px 16px;box-shadow:0 1px 6px rgba(0,0,0,0.06)}}
.g-ul li{{padding:5px 0 5px 22px;position:relative;font-size:0.9rem;line-height:1.6;border-bottom:1px solid #f5f5f5}}
.g-ul li:last-child{{border-bottom:none}}
.g-ul li::before{{content:'';position:absolute;left:4px;top:13px;width:9px;height:9px;border-radius:50%;background:var(--amarillo);border:2px solid var(--naranja)}}
.g-image{{text-align:center}}
.g-image img{{max-width:100%;border-radius:12px;box-shadow:var(--sombra)}}
.g-image figcaption{{font-size:0.75rem;color:#888;margin-top:6px;font-style:italic}}
.g-video-wrap{{position:relative;padding-bottom:56.25%;background:#000;border-radius:12px;overflow:hidden}}
.g-video-wrap>*{{position:absolute;inset:0;width:100%;height:100%}}
.g-video figcaption{{font-size:0.75rem;color:#888;margin-top:6px;text-align:center}}
.g-annotation{{background:#FFF3E0;border-left:4px solid var(--naranja);padding:12px 16px;border-radius:0 10px 10px 0;font-size:0.88rem;display:flex;gap:10px}}
.g-annotation::before{{content:'💬';flex-shrink:0}}
.g-callout{{display:flex;gap:12px;align-items:flex-start;padding:14px 18px;border-radius:12px;border-left:4px solid;font-size:0.88rem}}
.g-callout p{{margin:0;line-height:1.65}}
.g-callout-icon{{font-size:1.1rem;flex-shrink:0}}
.g-callout-info{{background:#E3F2FD;border-color:var(--azul);color:#0D47A1}}
.g-callout-warning{{background:#FFF3E0;border-color:var(--naranja);color:#E65100}}
.g-callout-success{{background:#E8F5E9;border-color:var(--verde);color:#1B5E20}}
.g-callout-danger{{background:#FFEBEE;border-color:#C62828;color:#B71C1C}}
.g-quote{{position:relative;padding:14px 20px 14px 30px;border-left:4px solid var(--amarillo);background:#FFFDE7;border-radius:0 10px 10px 0}}
.g-qmark{{position:absolute;top:-6px;left:8px;font-size:52px;line-height:1;color:var(--amarillo);opacity:0.3;font-family:Georgia,serif}}
.g-quote p{{font-style:italic;font-size:0.9rem;line-height:1.75}}
.g-quote-attr{{margin-top:6px;font-size:0.78rem;color:#888}}
.g-code{{border-radius:12px;overflow:hidden;background:#1e2733}}
.g-code-hdr{{display:flex;align-items:center;gap:8px;padding:8px 14px;background:#161e2b}}
.g-dots{{display:flex;gap:5px}}.g-dots span{{width:10px;height:10px;border-radius:50%;display:block}}
.g-dots span:nth-child(1){{background:#ff5f57}}.g-dots span:nth-child(2){{background:#febc2e}}.g-dots span:nth-child(3){{background:#28c840}}
.g-code-lang{{flex:1;text-align:center;font-size:0.68rem;color:#90a4ae;font-family:monospace;text-transform:uppercase}}
.g-copy-btn{{background:none;border:none;cursor:pointer;font-size:0.85rem;opacity:0.5;transition:opacity 0.15s;padding:2px 4px}}
.g-copy-btn:hover{{opacity:1}}
.g-code pre{{margin:0;padding:16px;overflow-x:auto;font-size:0.82rem;line-height:1.65}}
.g-code code{{font-family:'Cascadia Code','Fira Code',Consolas,monospace;color:#e2e8f0;white-space:pre}}
.g-table-wrap{{overflow-x:auto;border-radius:12px;box-shadow:0 2px 10px rgba(0,0,0,0.08)}}
.g-table-wrap table{{width:100%;border-collapse:collapse;background:#fff;font-size:0.85rem}}
.g-table-wrap thead{{background:var(--azul);color:#fff}}
.g-table-wrap th{{padding:10px 14px;text-align:left;font-size:0.75rem;font-weight:700;text-transform:uppercase}}
.g-table-wrap td{{padding:9px 14px;border-bottom:1px solid #eee}}
.g-table-wrap tbody tr:nth-child(even){{background:var(--gris2)}}
.g-table-wrap tbody tr:hover td{{background:#E3F2FD}}
.g-divider{{border:none;border-top:2px dashed #d0d7e3;margin:4px 0;grid-column:1/-1}}
.g-btn-wrap{{margin:2px 0}}
.g-btn{{display:inline-flex;align-items:center;gap:8px;background:var(--azul);color:#fff;padding:10px 22px;border-radius:25px;text-decoration:none;font-weight:800;font-size:0.88rem;font-family:'Nunito',sans-serif;transition:all 0.2s;box-shadow:0 3px 12px rgba(21,101,192,0.3)}}
.g-btn:hover{{background:var(--azul-oscuro);transform:translateY(-2px)}}
.g-btn-req{{background:var(--naranja);color:#fff;animation:reqPulse 2s ease-in-out infinite}}
.g-btn-req:hover{{animation:none;transform:translateY(-2px)}}
@keyframes reqPulse{{0%,100%{{box-shadow:0 3px 12px rgba(251,140,0,0.4)}}50%{{box-shadow:0 3px 24px rgba(251,140,0,0.8),0 0 0 6px rgba(251,140,0,0.15)}}}}
.g-btn-req.done{{background:var(--verde);animation:none}}
.g-req-badge{{font-size:0.68rem;background:rgba(0,0,0,0.2);padding:2px 8px;border-radius:10px}}

/* TABLE COMPARADOR */
.comparador{{border-radius:12px;overflow:hidden;box-shadow:0 2px 14px rgba(0,0,0,0.1)}}
.comp-label{{background:var(--azul-oscuro);color:var(--amarillo);font-size:0.7rem;font-weight:800;padding:7px 14px;text-align:center;letter-spacing:0.5px}}
.comp-hdr{{display:grid;grid-template-columns:1fr 1fr;background:var(--azul)}}
.comp-hdr .comp-a,.comp-hdr .comp-b{{padding:9px 14px;font-size:0.78rem;font-weight:700;color:#fff;font-family:'Fredoka One',cursive}}
.comp-row{{display:grid;grid-template-columns:1fr 1fr;border-bottom:1px solid #eee;cursor:pointer;transition:background 0.2s;background:#fff}}
.comp-row:last-child{{border-bottom:none}}
.comp-row:hover{{background:var(--gris)}}
.comp-row.revealed{{background:#E8F5E9}}
.comp-a{{padding:9px 14px;font-size:0.86rem;font-weight:700;color:var(--texto);display:flex;align-items:center;border-right:1px solid #eee}}
.comp-b{{padding:9px 14px;font-size:0.86rem;color:#555;display:flex;align-items:center;position:relative;overflow:hidden}}
.comp-veil{{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;background:var(--gris2);font-size:0.7rem;color:#999;font-weight:700;transition:opacity 0.3s}}
.comp-val{{opacity:0;transition:opacity 0.3s}}
.comp-row.revealed .comp-veil{{opacity:0}}
.comp-row.revealed .comp-val{{opacity:1}}

/* FINISH */
#finish-overlay{{display:none;position:fixed;inset:0;z-index:9999;background:linear-gradient(135deg,#E3F2FD,#F3E5F5,#E8F5E9);align-items:center;justify-content:center}}
#finish-overlay.show{{display:flex;animation:fadeSlide 0.4s ease}}
.certificado{{background:linear-gradient(135deg,#FFF8E1,#FFFDE7);border:4px solid var(--amarillo);border-radius:24px;padding:36px;text-align:center;position:relative;overflow:hidden;max-width:460px;width:90%;box-shadow:0 20px 60px rgba(0,0,0,0.15)}}
.certificado::before,.certificado::after{{content:'★';position:absolute;font-size:5rem;opacity:0.07;color:var(--amarillo)}}
.certificado::before{{top:10px;left:10px}}
.certificado::after{{bottom:10px;right:10px}}
.cert-icon{{font-size:3.5rem;margin-bottom:12px}}
.cert-titulo{{font-family:'Fredoka One',cursive;font-size:1.7rem;color:var(--azul-oscuro);margin-bottom:6px}}
.cert-sub{{font-size:0.85rem;color:#888;margin-bottom:10px}}
.cert-nombre{{font-family:'Fredoka One',cursive;font-size:1.2rem;color:var(--naranja);margin-bottom:10px}}
.cert-texto{{font-size:0.84rem;color:#666;line-height:1.6;margin-bottom:16px}}
.cert-sello{{width:64px;height:64px;border-radius:50%;background:var(--azul);margin:0 auto 14px;display:flex;align-items:center;justify-content:center;color:#fff;font-family:'Fredoka One',cursive;font-size:0.6rem;text-align:center;border:3px solid var(--amarillo)}}
.cert-restart{{background:var(--verde);color:#fff;border:none;border-radius:25px;padding:10px 28px;font-size:0.9rem;font-family:'Fredoka One',cursive;cursor:pointer;transition:all 0.2s}}
.cert-restart:hover{{background:var(--verde-claro);transform:translateY(-2px)}}

@media(max-width:768px){{
  :root{{--sb-w:0px}}
  .guide-sidebar{{display:none}}
  .phase-grid{{grid-template-columns:1fr;padding:16px}}
  .modulo-header{{padding:16px}}
  .phase-nav{{padding:14px 16px}}
}}
</style>
</head>
<body>

<!-- Portada -->
<div class="portada" id="portada">
  <div class="portada-bg"></div>
  <div class="estrellas" id="estrellas"></div>
  <div class="portada-content">
    <div class="badge-guia">🎓 GUÍA INTERACTIVA</div>
    <h1 class="titulo-portada">{title_esc}</h1>
    <p class="subtitulo-portada">Navega por cada módulo a tu ritmo</p>
    <button class="btn-empezar" onclick="startGuide(0)">▶ Empezar</button>
    <div class="mapa-section">
      <div class="mapa-titulo">🗺️ Mapa de módulos</div>
      <div class="mapa-grid">{mapa}</div>
    </div>
  </div>
</div>

<!-- Guide layout (sidebar + main) -->
<div class="guide-layout" id="guide-layout">

  <!-- Sidebar -->
  <aside class="guide-sidebar">
    <div class="sb-header">
      <span class="sb-logo">🎓 {title_esc[:24]}</span>
      <span class="sb-subtitle">{total} módulos</span>
    </div>
    <div class="sb-modules">
      {sidebar_items}
    </div>
    <div class="sb-footer">
      <div class="sb-xp-label">
        <span>Progreso</span>
        <span id="xp-pct">0%</span>
      </div>
      <div class="sb-xp-wrap"><div class="sb-xp-bar" id="xp-bar"></div></div>
    </div>
  </aside>

  <!-- Main content -->
  <div class="guide-main" id="guide-main">
    {phases_html}
  </div>
</div>

<!-- Finish overlay -->
<div id="finish-overlay">
  <div class="certificado">
    <div class="cert-icon">🏆</div>
    <h2 class="cert-titulo">¡Felicitaciones!</h2>
    <div class="cert-sub">Has completado exitosamente</div>
    <div class="cert-nombre">{title_esc}</div>
    <p class="cert-texto">Has navegado todos los módulos.<br>¡Excelente trabajo!</p>
    <div class="cert-sello">CERT<br>✓</div>
    <button class="cert-restart" onclick="restart()">↩ Volver al inicio</button>
  </div>
</div>

<script>
const TOTAL = {total};
let current = 0;
const done = new Set();
const phaseDone = new Set();

function startGuide(idx) {{
  document.getElementById('portada').style.display = 'none';
  document.getElementById('guide-layout').classList.add('visible');
  goTo(idx);
}}

function goTo(idx) {{
  if (idx < 0 || idx >= TOTAL) return;
  const nextBtn = document.getElementById('next-' + current);
  if (nextBtn && idx > current) {{
    const requires = JSON.parse(nextBtn.dataset.requires || '[]');
    const missing  = requires.filter(id => !done.has(id));
    if (missing.length > 0) {{
      missing.forEach(id => {{
        const el = document.getElementById('reqbtn-' + id);
        if (el) {{ el.style.transform = 'scale(1.1)'; setTimeout(() => {{ el.style.transform = ''; }}, 220); }}
      }});
      return;
    }}
  }}
  phaseDone.add(current);
  const prev = document.getElementById('phase-' + current);
  if (prev) prev.style.display = 'none';
  current = idx;
  const phase = document.getElementById('phase-' + current);
  if (phase) {{
    phase.style.display = '';
    phase.style.animation = 'none';
    phase.offsetHeight;
    phase.style.animation = '';
  }}
  updateProgress();
  const main = document.getElementById('guide-main');
  if (main) main.scrollTo({{top:0, behavior:'smooth'}});
  syncNextBtn();
}}

function updateProgress() {{
  document.querySelectorAll('.sb-item').forEach((btn, i) => {{
    btn.classList.toggle('active', i === current);
    btn.classList.toggle('done', phaseDone.has(i) && i !== current);
  }});
  const pct = phaseDone.size === 0 ? 0 : Math.round((phaseDone.size / TOTAL) * 100);
  const bar = document.getElementById('xp-bar');
  const lbl = document.getElementById('xp-pct');
  if (bar) bar.style.width = pct + '%';
  if (lbl) lbl.textContent = pct + '%';
}}

function syncNextBtn() {{
  const nextBtn = document.getElementById('next-' + current);
  if (!nextBtn) return;
  const requires = JSON.parse(nextBtn.dataset.requires || '[]');
  const missing  = requires.filter(id => !done.has(id));
  nextBtn.disabled = missing.length > 0;
  const old = nextBtn.parentElement.querySelector('.lock-hint');
  if (old) old.remove();
  if (missing.length > 0) {{
    const hint = document.createElement('span');
    hint.className = 'lock-hint';
    hint.textContent = '🔒 Completa la acción requerida para continuar';
    nextBtn.parentElement.appendChild(hint);
  }}
}}

function markDone(el) {{
  const id = el.dataset.reqid;
  if (!id) return;
  done.add(id);
  el.classList.add('done');
  const badge = el.querySelector('.g-req-badge');
  if (badge) badge.textContent = 'Completado';
  el.style.animation = 'none';
  syncNextBtn();
}}

function showFinish() {{
  phaseDone.add(current);
  updateProgress();
  document.getElementById('finish-overlay').classList.add('show');
}}

function restart() {{
  document.getElementById('finish-overlay').classList.remove('show');
  document.getElementById('guide-layout').classList.remove('visible');
  document.getElementById('portada').style.display = 'flex';
  done.clear(); phaseDone.clear();
  const ph = document.getElementById('phase-' + current);
  if (ph) ph.style.display = 'none';
  current = 0;
  const ph0 = document.getElementById('phase-0');
  if (ph0) ph0.style.display = '';
  document.querySelectorAll('.g-btn-req').forEach(b => {{
    b.classList.remove('done'); b.style.animation = '';
    const badge = b.querySelector('.g-req-badge');
    if (badge) badge.textContent = 'Requerido';
  }});
  updateProgress(); syncNextBtn();
}}

function copyCode(btn) {{
  const code = btn.closest('.g-code').querySelector('code');
  navigator.clipboard.writeText(code.textContent).then(() => {{
    btn.textContent = '✅';
    setTimeout(() => {{ btn.textContent = '📋'; }}, 2000);
  }});
}}

document.addEventListener('keydown', e => {{
  if (e.key === 'ArrowRight' || e.key === 'ArrowDown') goTo(current + 1);
  if (e.key === 'ArrowLeft'  || e.key === 'ArrowUp')   goTo(current - 1);
}});

// Starfield
(function() {{
  const c = document.getElementById('estrellas');
  if (!c) return;
  for (let i = 0; i < 55; i++) {{
    const s = document.createElement('div');
    s.className = 'estrella';
    s.style.left = Math.random() * 100 + '%';
    s.style.top  = Math.random() * 100 + '%';
    s.style.animationDelay = (Math.random() * 2) + 's';
    const sz = 3 + Math.random() * 5;
    s.style.width = sz + 'px'; s.style.height = sz + 'px';
    c.appendChild(s);
  }}
}})();

updateProgress();
syncNextBtn();
</script>
</body>
</html>"""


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

        elif btype == "flipcards":
            cards = b.get("cards", [])
            title = escape(b.get("title", "Tarjetas"))
            cid   = bid.replace("-","")[:8]
            card_html = "".join(
                f'<div class="fc-card" tabindex="0" aria-label="Voltear tarjeta">'
                f'<div class="fc-inner">'
                f'<div class="fc-front">{escape(c.get("front",""))}<span class="fc-hint">toca para voltear</span></div>'
                f'<div class="fc-back">{escape(c.get("back",""))}</div>'
                f'</div></div>'
                for c in cards
            )
            dots_html = "".join('<span class="sc-dot"></span>' for _ in range(0))
            parts.append(
                f'<div class="fc-wrap reveal" data-id="{bid}">'
                f'<div class="fc-label">Tarjetas interactivas · auto-generado</div>'
                f'<div class="fc-title">{title}</div>'
                f'<div class="fc-grid">{card_html}</div>'
                f'<div class="fc-counter">0 / {len(cards)} tarjetas vistas</div>'
                f'</div>'
            )

        elif btype == "stepcards":
            cards = b.get("cards", [])
            cid   = bid.replace("-","")[:8]
            cards_html = "".join(
                f'<div class="sc-card" id="sc-{cid}-{i}">'
                f'<div class="sc-num">Paso {i+1} de {len(cards)}</div>'
                f'<div class="sc-text">{escape(c.get("content",""))}</div>'
                f'</div>'
                for i, c in enumerate(cards)
            )
            dots_html = "".join('<span class="sc-dot"></span>' for _ in cards)
            parts.append(
                f'<div class="sc-wrap reveal" data-id="{bid}">'
                f'<div class="sc-label">Pasos interactivos · auto-generado</div>'
                f'<div class="sc-track">{cards_html}</div>'
                f'<div class="sc-nav">'
                f'<button class="sc-btn sc-btn-prev">← Anterior</button>'
                f'<div class="sc-dots">{dots_html}</div>'
                f'<button class="sc-btn sc-btn-next">Siguiente →</button>'
                f'</div></div>'
            )

        elif btype == "revealcards":
            cards = b.get("cards", [])
            items_html = "".join(
                f'<div class="rc-item">'
                f'<div class="rc-header">'
                f'<span class="rc-icon">{i+1}</span>'
                f'<span>{escape(c.get("content","")[:70])}{"…" if len(c.get("content",""))>70 else ""}</span>'
                f'<span class="rc-chevron">▼</span>'
                f'</div>'
                f'<div class="rc-body">{escape(c.get("content",""))}</div>'
                f'</div>'
                for i, c in enumerate(cards)
            )
            parts.append(
                f'<div class="rc-wrap reveal" data-id="{bid}">'
                f'<div class="rc-label">Lista interactiva · auto-generado</div>'
                f'<div class="rc-grid">{items_html}</div>'
                f'</div>'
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

  /* ══════════════════════════════════════════════
     INTERACTIVE AUTO-GENERATED BLOCKS
     ══════════════════════════════════════════════ */

  /* ── Flip Cards ── */
  .fc-wrap{{margin:24px 0}}
  .fc-label{{
    font-size:11px;font-weight:700;text-transform:uppercase;
    letter-spacing:.8px;color:var(--muted);
    display:flex;align-items:center;gap:6px;margin-bottom:12px;
  }}
  .fc-label::before{{content:'✨';font-style:normal}}
  .fc-title{{font-size:15px;font-weight:700;color:var(--primary);margin-bottom:14px}}
  .fc-grid{{
    display:grid;
    grid-template-columns:repeat(auto-fill,minmax(180px,1fr));
    gap:14px;
  }}
  .fc-card{{height:140px;cursor:pointer;perspective:700px;}}
  .fc-inner{{
    position:relative;width:100%;height:100%;
    transition:transform .55s cubic-bezier(.4,0,.2,1);
    transform-style:preserve-3d;
  }}
  .fc-card.flipped .fc-inner{{transform:rotateY(180deg)}}
  .fc-front,.fc-back{{
    position:absolute;inset:0;border-radius:var(--radius-lg);
    display:flex;align-items:center;justify-content:center;
    padding:14px;text-align:center;
    backface-visibility:hidden;
  }}
  .fc-front{{
    background:linear-gradient(135deg,var(--primary) 0%,var(--primary-dark) 100%);
    color:#fff;font-size:13px;font-weight:600;line-height:1.4;
    box-shadow:0 4px 16px rgba(26,74,138,.25);
  }}
  .fc-front .fc-hint{{
    position:absolute;bottom:8px;right:10px;
    font-size:10px;opacity:.55;
  }}
  .fc-back{{
    background:var(--white);color:var(--text);
    border:2px solid var(--primary);font-size:12.5px;line-height:1.5;
    transform:rotateY(180deg);
    box-shadow:0 4px 16px rgba(0,0,0,.08);
  }}
  .fc-counter{{
    font-size:12px;color:var(--muted);margin-top:10px;text-align:right;
  }}

  /* ── Step Cards ── */
  .sc-wrap{{margin:24px 0}}
  .sc-label{{
    font-size:11px;font-weight:700;text-transform:uppercase;
    letter-spacing:.8px;color:var(--muted);
    display:flex;align-items:center;gap:6px;margin-bottom:12px;
  }}
  .sc-label::before{{content:'▶';font-style:normal;color:var(--primary)}}
  .sc-track{{position:relative}}
  .sc-card{{
    display:none;
    background:var(--white);border-radius:var(--radius-lg);
    border-left:5px solid var(--accent);
    padding:20px 24px;
    box-shadow:var(--shadow);
    animation:fcFadeIn .35s ease;
  }}
  .sc-card.active{{display:block}}
  @keyframes fcFadeIn{{from{{opacity:0;transform:translateY(8px)}}to{{opacity:1;transform:none}}}}
  .sc-num{{
    font-size:11px;font-weight:700;color:var(--accent);
    text-transform:uppercase;letter-spacing:.5px;margin-bottom:6px;
  }}
  .sc-text{{font-size:14px;line-height:1.7;color:var(--text)}}
  .sc-nav{{
    display:flex;align-items:center;justify-content:space-between;
    margin-top:12px;
  }}
  .sc-btn{{
    padding:7px 18px;border:none;border-radius:var(--radius);
    font-size:13px;font-weight:600;cursor:pointer;
    transition:background var(--transition),transform var(--transition);
  }}
  .sc-btn-prev{{background:var(--primary-light);color:var(--primary)}}
  .sc-btn-prev:hover{{background:var(--border)}}
  .sc-btn-next{{background:var(--primary);color:#fff}}
  .sc-btn-next:hover{{background:var(--primary-dark);transform:translateY(-1px)}}
  .sc-btn:disabled{{opacity:.35;cursor:not-allowed;transform:none}}
  .sc-dots{{display:flex;gap:6px}}
  .sc-dot{{
    width:8px;height:8px;border-radius:50%;
    background:var(--border);transition:background .2s;
  }}
  .sc-dot.on{{background:var(--primary)}}

  /* ── Reveal Cards ── */
  .rc-wrap{{margin:24px 0}}
  .rc-label{{
    font-size:11px;font-weight:700;text-transform:uppercase;
    letter-spacing:.8px;color:var(--muted);
    display:flex;align-items:center;gap:6px;margin-bottom:12px;
  }}
  .rc-label::before{{content:'👆';font-style:normal}}
  .rc-grid{{display:flex;flex-direction:column;gap:8px}}
  .rc-item{{
    background:var(--white);border-radius:var(--radius);
    border:1px solid var(--border);overflow:hidden;
    transition:box-shadow var(--transition);
  }}
  .rc-item:hover{{box-shadow:var(--shadow)}}
  .rc-item.open{{border-color:var(--primary)}}
  .rc-header{{
    display:flex;align-items:center;gap:10px;
    padding:12px 16px;cursor:pointer;
    font-size:14px;font-weight:600;color:var(--text);
    user-select:none;
  }}
  .rc-icon{{
    width:28px;height:28px;border-radius:50%;
    background:var(--primary-light);color:var(--primary);
    display:flex;align-items:center;justify-content:center;
    font-size:12px;font-weight:800;flex-shrink:0;
  }}
  .rc-chevron{{margin-left:auto;color:var(--muted);transition:transform .25s;font-size:12px}}
  .rc-item.open .rc-chevron{{transform:rotate(180deg)}}
  .rc-body{{
    display:none;padding:0 16px 14px 54px;
    font-size:14px;line-height:1.7;color:var(--text);
  }}
  .rc-item.open .rc-body{{display:block;animation:fcFadeIn .25s ease}}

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

// ── Flip Cards ───────────────────────────────────────────────────────────────
document.querySelectorAll('.fc-card').forEach(card => {{
  card.addEventListener('click', () => {{
    card.classList.toggle('flipped');
    const wrap = card.closest('.fc-wrap');
    const all  = wrap.querySelectorAll('.fc-card');
    const seen = wrap.querySelectorAll('.fc-card.flipped').length;
    const counter = wrap.querySelector('.fc-counter');
    if (counter) counter.textContent = `${{seen}} / ${{all.length}} tarjetas vistas`;
  }});
}});

// ── Step Cards ────────────────────────────────────────────────────────────────
document.querySelectorAll('.sc-wrap').forEach(wrap => {{
  let cur = 0;
  const cards = wrap.querySelectorAll('.sc-card');
  const dots  = wrap.querySelectorAll('.sc-dot');
  const prev  = wrap.querySelector('.sc-btn-prev');
  const next  = wrap.querySelector('.sc-btn-next');

  function showStep(n) {{
    cards.forEach((c,i) => c.classList.toggle('active', i === n));
    dots.forEach((d,i)  => d.classList.toggle('on', i === n));
    if (prev) prev.disabled = n === 0;
    if (next) next.disabled = n === cards.length - 1;
    cur = n;
  }}
  if (prev) prev.addEventListener('click', () => showStep(Math.max(0, cur - 1)));
  if (next) next.addEventListener('click', () => showStep(Math.min(cards.length - 1, cur + 1)));
  showStep(0);
}});

// ── Reveal Cards ─────────────────────────────────────────────────────────────
document.querySelectorAll('.rc-header').forEach(hdr => {{
  hdr.addEventListener('click', () => {{
    hdr.closest('.rc-item').classList.toggle('open');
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
