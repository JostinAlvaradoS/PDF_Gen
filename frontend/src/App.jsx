import { useState, useRef, useEffect } from "react"

const API = "http://localhost:8000"

// ── Palette & shared styles ──────────────────────────────────────────────────
const C = {
  primary: "#1a4a8a",
  primaryLight: "#e8f0fb",
  accent: "#c8973a",
  border: "#d0d7e3",
  text: "#1e2533",
  muted: "#6b7a99",
  bg: "#f7f8fc",
  white: "#ffffff",
  danger: "#d32f2f",
  success: "#2e7d32",
}

const S = {
  btn: (bg = C.primary, color = "#fff") => ({
    background: bg, color, border: "none", borderRadius: 8,
    padding: "8px 16px", fontWeight: 600, fontSize: 13,
    cursor: "pointer", display: "inline-flex", alignItems: "center",
    gap: 6, whiteSpace: "nowrap",
    transition: "background .15s, transform .1s",
  }),
  input: {
    border: `1px solid ${C.border}`, borderRadius: 6,
    padding: "7px 10px", fontSize: 13, width: "100%",
    outline: "none", fontFamily: "inherit",
    boxSizing: "border-box",
  },
}

// ── Accent color by block type ────────────────────────────────────────────────
const ACCENT_BY_TYPE = {
  h1: "#1a4a8a",
  h2: "#c8973a",
  h3: "#6b7a99",
  text: "transparent",
  bullet: "#c8973a",
  table: "#1a4a8a",
  image: "#2e7d32",
  video: "#7b1fa2",
  "callout-info": "#1565c0",
  "callout-warning": "#e65100",
  "callout-success": "#2e7d32",
  "callout-danger": "#c62828",
  quote: "#c8973a",
  code: "#263238",
  button: "#1a4a8a",
  annotation: "#f57f17",
  divider: "transparent",
}

function getAccent(block) {
  if (block.type === "callout") return ACCENT_BY_TYPE[`callout-${block.variant || "info"}`] || C.primary
  return ACCENT_BY_TYPE[block.type] || C.primary
}

// ── Callout config ────────────────────────────────────────────────────────────
const CALLOUT = {
  info:    { bg: "#e3f2fd", border: "#1565c0", icon: "ℹ️", color: "#0d47a1" },
  warning: { bg: "#fff3e0", border: "#e65100", icon: "⚠️", color: "#bf360c" },
  success: { bg: "#e8f5e9", border: "#2e7d32", icon: "✅", color: "#1b5e20" },
  danger:  { bg: "#ffebee", border: "#c62828", icon: "🚫", color: "#b71c1c" },
}

// ── helpers ───────────────────────────────────────────────────────────────────
function toEmbedUrl(url) {
  if (!url) return ""
  const yt = url.match(/(?:youtube\.com\/watch\?v=|youtu\.be\/)([^&?/]+)/)
  if (yt) return `https://www.youtube.com/embed/${yt[1]}`
  const vm = url.match(/vimeo\.com\/(\d+)/)
  if (vm) return `https://player.vimeo.com/video/${vm[1]}`
  return url
}

// ── Section header for sidebar / panel ───────────────────────────────────────
function SectionHeader({ children }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8, margin: "14px 0 8px" }}>
      <span style={{ fontSize: 10, fontWeight: 700, textTransform: "uppercase", letterSpacing: ".8px", color: C.muted, whiteSpace: "nowrap" }}>
        {children}
      </span>
      <div style={{ flex: 1, height: 1, background: C.border }} />
    </div>
  )
}

// ── Block renderers ───────────────────────────────────────────────────────────
function BlockView({ block, onEdit, onDelete, onMoveUp, onMoveDown, onSelect, onDuplicate, selected }) {
  const [hovered, setHovered] = useState(false)
  const { type, content } = block
  const accent = getAccent(block)

  const wrap = (children) => (
    <div
      onClick={() => onSelect(block.id)}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      style={{
        position: "relative",
        marginBottom: 10,
        background: C.white,
        boxShadow: selected
          ? `0 0 0 2px ${C.primary}, 0 1px 4px rgba(0,0,0,.07)`
          : "0 1px 4px rgba(0,0,0,.07)",
        borderRadius: 10,
        padding: 14,
        borderLeft: `4px solid ${accent}`,
        transition: "box-shadow .15s, background .15s",
        cursor: "pointer",
        background: hovered && !selected ? "#f0f4ff" : C.white,
      }}
    >
      {selected && (
        <div style={{
          position: "absolute", top: -12, left: 14, zIndex: 10,
          background: C.primaryLight, color: C.primary,
          fontSize: 10, fontWeight: 700, padding: "2px 8px",
          borderRadius: 99, border: `1px solid ${C.border}`,
          textTransform: "uppercase", letterSpacing: ".4px",
        }}>
          {block.type}
        </div>
      )}
      {selected && (
        <div style={{ position: "absolute", top: -14, right: 4, display: "flex", gap: 4, zIndex: 10 }}>
          {[
            { icon: "✏️", title: "Editar", action: onEdit },
            { icon: "⬆️", title: "Subir", action: onMoveUp },
            { icon: "⬇️", title: "Bajar", action: onMoveDown },
            { icon: "📋", title: "Duplicar", action: onDuplicate },
            { icon: "🗑️", title: "Eliminar", action: onDelete, color: C.danger },
          ].map(({ icon, title, action, color }) => (
            <button
              key={title}
              title={title}
              onClick={e => { e.stopPropagation(); action() }}
              style={{ ...S.btn(color || C.primary), padding: "2px 8px", fontSize: 12 }}
            >
              {icon}
            </button>
          ))}
        </div>
      )}
      {children}
    </div>
  )

  if (type === "h1") return wrap(<h1 style={{ fontSize: "1.55rem", fontWeight: 700, color: C.primary, borderBottom: `3px solid ${C.accent}`, paddingBottom: 8, marginBottom: 4, marginTop: 0 }}>{content}</h1>)
  if (type === "h2") return wrap(<h2 style={{ fontSize: "1.15rem", fontWeight: 700, color: C.primary, borderLeft: `4px solid ${C.accent}`, paddingLeft: 12, marginBottom: 4, marginTop: 0 }}>{content}</h2>)
  if (type === "h3") return wrap(<h3 style={{ fontSize: "1rem", fontWeight: 600, color: C.text, textTransform: "uppercase", letterSpacing: ".4px", marginBottom: 4, marginTop: 0 }}>{content}</h3>)

  if (type === "text") return wrap(<p style={{ fontSize: 14, lineHeight: 1.65, color: C.text, whiteSpace: "pre-wrap", margin: 0 }}>{content}</p>)

  if (type === "bullet") return wrap(
    <ul style={{ paddingLeft: 24, margin: 0 }}>
      <li style={{ fontSize: 14, lineHeight: 1.65, color: C.text }}>{content}</li>
    </ul>
  )

  if (type === "table") return wrap(
    <div style={{ overflowX: "auto", borderRadius: 6, boxShadow: "0 2px 8px rgba(0,0,0,.08)" }}>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13, background: C.white }}>
        {block.headers?.length > 0 && (
          <thead>
            <tr>
              {block.headers.map((h, i) => (
                <th key={i} style={{ background: C.primary, color: "#fff", padding: "9px 12px", textAlign: "left", fontSize: 12, fontWeight: 600, textTransform: "uppercase", letterSpacing: ".3px" }}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
        )}
        <tbody>
          {block.rows?.map((row, ri) => (
            <tr key={ri} style={{ background: ri % 2 === 0 ? C.white : C.primaryLight }}>
              {row.map((cell, ci) => (
                <td key={ci} style={{ padding: "7px 12px", borderBottom: `1px solid ${C.border}`, verticalAlign: "top" }}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )

  if (type === "image") return wrap(
    <figure style={{ textAlign: "center", margin: 0 }}>
      <img src={content} alt={block.filename || "imagen"} style={{ maxWidth: "100%", borderRadius: 6, boxShadow: "0 2px 8px rgba(0,0,0,.1)" }} />
      {block.filename && <figcaption style={{ fontSize: 12, color: C.muted, marginTop: 4 }}>{block.filename}</figcaption>}
    </figure>
  )

  if (type === "annotation") return wrap(
    <div style={{ background: "#fffbe6", borderLeft: `4px solid #f0c040`, padding: "10px 14px", borderRadius: 6, fontStyle: "italic", color: "#5a4a00", fontSize: 13 }}>
      💬 {content}
    </div>
  )

  if (type === "button") return wrap(
    <div>
      <a href={block.href || "#"} style={{
        display: "inline-flex", alignItems: "center", gap: 6,
        background: block.required ? C.accent : C.primary,
        color: block.required ? "#000" : "#fff",
        padding: "10px 22px", borderRadius: 8,
        textDecoration: "none", fontWeight: 600, fontSize: 14,
        border: block.required ? `2px solid ${C.accent}` : "2px solid transparent",
        boxShadow: block.required ? `0 0 0 3px ${C.accent}33` : "none",
      }}>
        {block.hrefType === "file" ? "📎" : "↗"} {block.label || "Botón"}
        {block.required && <span style={{ fontSize: 10, background: "#000", color: "#fff", padding: "1px 6px", borderRadius: 10, marginLeft: 4 }}>REQUERIDO</span>}
        {block.attachName && <span style={{ fontSize: 11, opacity: .7 }}>({block.attachName})</span>}
      </a>
    </div>
  )

  if (type === "video") {
    const src = block.src || ""
    const isFile = block.srcType === "file" || src.startsWith("data:")
    const embedSrc = isFile ? src : toEmbedUrl(src)
    return wrap(
      <figure style={{ margin: 0 }}>
        <div style={{ borderRadius: 8, overflow: "hidden", background: "#000", aspectRatio: "16/9", maxWidth: "100%" }}>
          {isFile ? (
            <video src={embedSrc} controls style={{ width: "100%", height: "100%", display: "block" }} />
          ) : embedSrc ? (
            <iframe src={embedSrc} style={{ width: "100%", height: "100%", border: "none" }}
              allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
              allowFullScreen />
          ) : (
            <div style={{ display: "flex", alignItems: "center", justifyContent: "center", height: "100%", color: "#fff", fontSize: 13 }}>
              🎬 Sin video — haz clic en Editar para cargar uno
            </div>
          )}
        </div>
        {block.caption && <figcaption style={{ fontSize: 12, color: C.muted, marginTop: 6, textAlign: "center" }}>{block.caption}</figcaption>}
      </figure>
    )
  }

  if (type === "divider") return wrap(<hr style={{ border: "none", borderTop: `2px solid ${C.border}`, margin: "4px 0" }} />)

  if (type === "flipcards") {
    const cards = block.cards || []
    return wrap(
      <div style={{ background: "linear-gradient(135deg,#f0f4fb,#e8f0fb)", borderRadius: 12, padding: 14, border: `1px dashed ${C.border}` }}>
        <div style={{ fontSize: 10, fontWeight: 700, textTransform: "uppercase", letterSpacing: ".7px", color: C.muted, marginBottom: 8 }}>✨ Flip Cards · {cards.length} tarjetas</div>
        {block.title && <div style={{ fontSize: 13, fontWeight: 700, color: C.primary, marginBottom: 8 }}>{block.title}</div>}
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {cards.slice(0, 4).map((c, i) => (
            <div key={i} style={{ background: C.primary, color: "#fff", borderRadius: 8, padding: "7px 11px", fontSize: 11, fontWeight: 600, maxWidth: 140 }}>{c.front}</div>
          ))}
          {cards.length > 4 && <div style={{ background: C.border, borderRadius: 8, padding: "7px 11px", fontSize: 11, color: C.muted }}>+{cards.length - 4} más</div>}
        </div>
      </div>
    )
  }

  if (type === "stepcards") {
    const cards = block.cards || []
    return wrap(
      <div style={{ background: "#fff8e1", borderRadius: 12, padding: 14, border: `1px dashed ${C.accent}` }}>
        <div style={{ fontSize: 10, fontWeight: 700, textTransform: "uppercase", letterSpacing: ".7px", color: C.accent, marginBottom: 8 }}>▶ Steps · {cards.length} pasos</div>
        {cards.slice(0, 3).map((c, i) => (
          <div key={i} style={{ display: "flex", gap: 8, alignItems: "flex-start", marginBottom: 4 }}>
            <span style={{ background: C.accent, color: "#000", borderRadius: "50%", width: 18, height: 18, display: "flex", alignItems: "center", justifyContent: "center", fontSize: 10, fontWeight: 800, flexShrink: 0 }}>{i + 1}</span>
            <span style={{ fontSize: 12, color: C.text }}>{c.content?.slice(0, 60)}{c.content?.length > 60 ? "…" : ""}</span>
          </div>
        ))}
        {cards.length > 3 && <div style={{ fontSize: 11, color: C.muted, paddingLeft: 26 }}>+{cards.length - 3} más…</div>}
      </div>
    )
  }

  if (type === "revealcards") {
    const cards = block.cards || []
    return wrap(
      <div style={{ background: "#f3f8ff", borderRadius: 12, padding: 14, border: `1px dashed ${C.primary}` }}>
        <div style={{ fontSize: 10, fontWeight: 700, textTransform: "uppercase", letterSpacing: ".7px", color: C.primary, marginBottom: 8 }}>👆 Reveal Cards · {cards.length} elementos</div>
        {cards.slice(0, 3).map((c, i) => (
          <div key={i} style={{ display: "flex", gap: 8, alignItems: "center", padding: "5px 8px", background: "#fff", borderRadius: 6, marginBottom: 4, fontSize: 12 }}>
            <span style={{ width: 18, height: 18, background: C.primaryLight, color: C.primary, borderRadius: "50%", display: "flex", alignItems: "center", justifyContent: "center", fontSize: 10, fontWeight: 800, flexShrink: 0 }}>{i + 1}</span>
            {c.content?.slice(0, 55)}{c.content?.length > 55 ? "…" : ""}
          </div>
        ))}
        {cards.length > 3 && <div style={{ fontSize: 11, color: C.muted, paddingLeft: 26 }}>+{cards.length - 3} más…</div>}
      </div>
    )
  }

  if (type === "step") {
    const stepNum = block.stepNum || "?"
    return wrap(
      <div style={{
        background: `linear-gradient(135deg, ${C.primary} 0%, #0f3266 100%)`,
        borderRadius: 12, padding: "20px 24px", color: "#fff",
        display: "flex", alignItems: "center", gap: 16,
      }}>
        <div style={{
          width: 48, height: 48, borderRadius: "50%",
          background: "rgba(255,255,255,.2)", border: "2px solid rgba(255,255,255,.5)",
          display: "flex", alignItems: "center", justifyContent: "center",
          fontSize: 20, fontWeight: 800, flexShrink: 0,
        }}>{stepNum}</div>
        <div>
          <div style={{ fontWeight: 700, fontSize: 16, marginBottom: 2 }}>{block.title || "Nuevo paso"}</div>
          {block.description && <div style={{ fontSize: 13, opacity: .75 }}>{block.description}</div>}
        </div>
        <div style={{ marginLeft: "auto", fontSize: 11, opacity: .6, background: "rgba(255,255,255,.15)", padding: "3px 10px", borderRadius: 20 }}>PASO</div>
      </div>
    )
  }

  if (type === "callout") {
    const v = CALLOUT[block.variant || "info"]
    return wrap(
      <div style={{ background: v.bg, borderLeft: `4px solid ${v.border}`, borderRadius: 8, padding: "12px 16px", display: "flex", gap: 12, alignItems: "flex-start" }}>
        <span style={{ fontSize: 18, flexShrink: 0 }}>{v.icon}</span>
        <p style={{ margin: 0, color: v.color, fontSize: 14, lineHeight: 1.6 }}>{content}</p>
      </div>
    )
  }

  if (type === "quote") {
    return wrap(
      <blockquote style={{ borderLeft: `4px solid ${C.accent}`, margin: 0, padding: "12px 20px", position: "relative" }}>
        <span style={{ fontSize: 48, color: C.accent, opacity: .25, position: "absolute", top: -8, left: 12, lineHeight: 1, fontFamily: "Georgia, serif" }}>"</span>
        <p style={{ fontStyle: "italic", fontSize: 15, lineHeight: 1.7, color: C.text, margin: 0, paddingLeft: 8 }}>{content}</p>
        {block.attribution && <footer style={{ marginTop: 8, fontSize: 13, color: C.muted, paddingLeft: 8 }}>— {block.attribution}</footer>}
      </blockquote>
    )
  }

  if (type === "code") {
    return wrap(
      <div style={{ position: "relative" }}>
        {block.language && <span style={{ position: "absolute", top: 10, right: 12, fontSize: 11, color: "#90a4ae", fontFamily: "monospace", textTransform: "uppercase", letterSpacing: 1 }}>{block.language}</span>}
        <pre style={{ background: "#1e2733", color: "#e2e8f0", borderRadius: 8, padding: "16px 20px", overflowX: "auto", fontSize: 13, lineHeight: 1.6, margin: 0, fontFamily: "'Cascadia Code', 'Fira Code', 'Consolas', monospace" }}>
          <code>{content}</code>
        </pre>
      </div>
    )
  }

  return wrap(<div style={{ background: "#eee", padding: 8, borderRadius: 4, fontSize: 12, color: C.muted }}>[{type}] {content}</div>)
}

// ── readFileAsDataURL ─────────────────────────────────────────────────────────
function readFileAsDataURL(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = e => resolve(e.target.result)
    reader.onerror = reject
    reader.readAsDataURL(file)
  })
}

// ── UploadZone ────────────────────────────────────────────────────────────────
function UploadZone({ accept, label, onFile, children }) {
  const ref = useRef()
  const [over, setOver] = useState(false)

  const handleDrop = async (e) => {
    e.preventDefault(); setOver(false)
    const file = e.dataTransfer.files[0]
    if (file) onFile(file)
  }

  return (
    <div
      onClick={() => ref.current.click()}
      onDragOver={e => { e.preventDefault(); setOver(true) }}
      onDragLeave={() => setOver(false)}
      onDrop={handleDrop}
      style={{
        border: `2px dashed ${over ? C.primary : C.border}`,
        borderRadius: 8, padding: "18px 14px", textAlign: "center",
        cursor: "pointer", background: over ? C.primaryLight : C.bg,
        transition: "all .15s", marginBottom: 10,
      }}
    >
      <input ref={ref} type="file" accept={accept} hidden onChange={e => e.target.files[0] && onFile(e.target.files[0])} />
      {children || <span style={{ fontSize: 13, color: C.muted }}>{label}</span>}
    </div>
  )
}

// ── Edit Modal ────────────────────────────────────────────────────────────────
function EditModal({ block, onSave, onClose }) {
  const [draft, setDraft] = useState({ ...block })

  const update = (key, val) => setDraft(d => ({ ...d, [key]: val }))

  const updateRow = (ri, ci, val) => {
    const rows = draft.rows.map((r, i) => i === ri ? r.map((c, j) => j === ci ? val : c) : r)
    setDraft(d => ({ ...d, rows }))
  }
  const updateHeader = (ci, val) => {
    const headers = draft.headers.map((h, i) => i === ci ? val : h)
    setDraft(d => ({ ...d, headers }))
  }
  const addRow = () => setDraft(d => ({ ...d, rows: [...(d.rows || []), Array((d.headers || []).length).fill("")] }))
  const removeRow = (ri) => setDraft(d => ({ ...d, rows: d.rows.filter((_, i) => i !== ri) }))

  const handleImageFile = async (file) => {
    const dataUrl = await readFileAsDataURL(file)
    setDraft(d => ({ ...d, content: dataUrl, filename: file.name }))
  }

  const handleVideoFile = async (file) => {
    const dataUrl = await readFileAsDataURL(file)
    setDraft(d => ({ ...d, src: dataUrl, srcType: "file", caption: d.caption || file.name }))
  }

  const handleAttachFile = async (file) => {
    const dataUrl = await readFileAsDataURL(file)
    setDraft(d => ({ ...d, href: dataUrl, attachName: file.name, hrefType: "file" }))
  }

  const Label = ({ children }) => (
    <label style={{ fontSize: 12, color: C.muted, display: "block", marginBottom: 4, fontWeight: 600 }}>
      {children}
    </label>
  )
  const Field = ({ children, mb = 14 }) => (
    <div style={{ marginBottom: mb }}>{children}</div>
  )
  const Divider = () => (
    <div style={{ textAlign: "center", fontSize: 11, color: C.muted, margin: "8px 0", position: "relative" }}>
      <span style={{ background: C.white, padding: "0 8px", position: "relative", zIndex: 1 }}>o</span>
      <hr style={{ position: "absolute", top: "50%", left: 0, right: 0, border: "none", borderTop: `1px solid ${C.border}`, margin: 0 }} />
    </div>
  )

  return (
    <div
      style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,.55)", zIndex: 1000, display: "flex", alignItems: "center", justifyContent: "center", padding: 20 }}
      onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}
    >
      <div style={{ background: C.white, borderRadius: 12, padding: 28, width: "100%", maxWidth: 640, maxHeight: "88vh", overflow: "auto", boxShadow: "0 12px 48px rgba(0,0,0,.25)" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 20 }}>
          <h3 style={{ color: C.primary, fontSize: 16, margin: 0 }}>✏️ Editar bloque — <code style={{ background: C.primaryLight, padding: "2px 6px", borderRadius: 4, fontSize: 13 }}>{draft.type}</code></h3>
          <button onClick={onClose} style={{ ...S.btn("#888"), padding: "4px 10px" }}>✕</button>
        </div>

        {/* Type selector */}
        <Field>
          <Label>Tipo de bloque</Label>
          <select value={draft.type} onChange={e => update("type", e.target.value)} style={{ ...S.input, width: "auto" }}>
            {["h1","h2","h3","text","bullet","table","annotation","button","divider","image","video","callout","quote","code","step"].map(t =>
              <option key={t} value={t}>{t}</option>
            )}
          </select>
        </Field>

        {/* Text content */}
        {["h1","h2","h3","text","bullet","annotation"].includes(draft.type) && (
          <Field>
            <Label>Contenido</Label>
            <textarea
              value={draft.content || ""}
              onChange={e => update("content", e.target.value)}
              rows={draft.type === "text" ? 6 : 2}
              style={{ ...S.input, resize: "vertical" }}
              autoFocus
            />
          </Field>
        )}

        {/* Image */}
        {draft.type === "image" && (
          <>
            {draft.content && (
              <Field>
                <Label>Vista previa</Label>
                <div style={{ textAlign: "center", background: "#f0f0f0", borderRadius: 8, padding: 10, marginBottom: 8 }}>
                  <img src={draft.content} alt="" style={{ maxWidth: "100%", maxHeight: 200, borderRadius: 6, objectFit: "contain" }} />
                </div>
              </Field>
            )}
            <Field>
              <Label>Subir imagen</Label>
              <UploadZone accept="image/*" onFile={handleImageFile}>
                <div style={{ fontSize: 28, marginBottom: 4 }}>🖼️</div>
                <p style={{ fontSize: 13, color: C.primary, fontWeight: 600, margin: 0 }}>Arrastra una imagen aquí</p>
                <p style={{ fontSize: 11, color: C.muted, margin: "4px 0 0" }}>o haz clic para seleccionar · PNG, JPG, GIF, WebP</p>
              </UploadZone>
            </Field>
            <Divider />
            <Field>
              <Label>URL de imagen externa</Label>
              <input
                value={draft.content?.startsWith("data:") ? "" : (draft.content || "")}
                onChange={e => update("content", e.target.value)}
                style={S.input} placeholder="https://ejemplo.com/imagen.png"
              />
            </Field>
            <Field mb={0}>
              <Label>Descripción / pie de foto</Label>
              <input value={draft.filename || ""} onChange={e => update("filename", e.target.value)} style={S.input} placeholder="Descripción de la imagen" />
            </Field>
          </>
        )}

        {/* Video */}
        {draft.type === "video" && (
          <>
            {draft.src && (
              <Field>
                <Label>Vista previa</Label>
                <div style={{ borderRadius: 8, overflow: "hidden", background: "#000", aspectRatio: "16/9" }}>
                  {draft.srcType === "file" || draft.src?.startsWith("data:") ? (
                    <video src={draft.src} controls style={{ width: "100%", height: "100%", display: "block" }} />
                  ) : (
                    <iframe
                      src={toEmbedUrl(draft.src)}
                      style={{ width: "100%", height: "100%", border: "none" }}
                      allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                      allowFullScreen
                    />
                  )}
                </div>
              </Field>
            )}
            <Field>
              <Label>URL de video (YouTube, Vimeo o .mp4 directo)</Label>
              <input
                value={draft.srcType === "file" ? "" : (draft.src || "")}
                onChange={e => setDraft(d => ({ ...d, src: e.target.value, srcType: "url" }))}
                style={S.input} placeholder="https://youtube.com/watch?v=... o https://video.mp4"
              />
            </Field>
            <Divider />
            <Field>
              <Label>Subir video local</Label>
              <UploadZone accept="video/*" onFile={handleVideoFile}>
                <div style={{ fontSize: 28, marginBottom: 4 }}>🎬</div>
                <p style={{ fontSize: 13, color: C.primary, fontWeight: 600, margin: 0 }}>Arrastra un video aquí</p>
                <p style={{ fontSize: 11, color: C.muted, margin: "4px 0 0" }}>o haz clic para seleccionar · MP4, WebM, OGG</p>
              </UploadZone>
              {draft.srcType === "file" && draft.caption && (
                <p style={{ fontSize: 11, color: C.success, marginTop: 4 }}>✅ Archivo cargado: {draft.caption}</p>
              )}
            </Field>
            <Field mb={0}>
              <Label>Título / descripción del video</Label>
              <input value={draft.caption || ""} onChange={e => update("caption", e.target.value)} style={S.input} placeholder="Descripción del video" />
            </Field>
          </>
        )}

        {/* Button */}
        {draft.type === "button" && (
          <>
            <Field>
              <Label>Etiqueta del botón</Label>
              <input value={draft.label || ""} onChange={e => update("label", e.target.value)} style={S.input} placeholder="Texto del botón" autoFocus />
            </Field>
            <Field>
              <Label>URL destino</Label>
              <input
                value={draft.hrefType === "file" ? "" : (draft.href || "")}
                onChange={e => setDraft(d => ({ ...d, href: e.target.value, hrefType: "url", attachName: undefined }))}
                style={S.input} placeholder="https://..."
              />
            </Field>
            <Divider />
            <Field>
              <Label>Adjuntar archivo descargable</Label>
              <UploadZone accept="*/*" onFile={handleAttachFile}>
                <div style={{ fontSize: 26, marginBottom: 4 }}>📎</div>
                <p style={{ fontSize: 13, color: C.primary, fontWeight: 600, margin: 0 }}>Arrastra un archivo aquí</p>
                <p style={{ fontSize: 11, color: C.muted, margin: "4px 0 0" }}>PDF, DOCX, ZIP, imágenes…</p>
              </UploadZone>
              {draft.hrefType === "file" && draft.attachName && (
                <p style={{ fontSize: 11, color: C.success }}>✅ Archivo adjunto: <strong>{draft.attachName}</strong></p>
              )}
            </Field>
            <Field>
              <Label>Comportamiento en guía interactiva</Label>
              <label style={{ display: "flex", alignItems: "center", gap: 10, cursor: "pointer", padding: "10px 14px", background: draft.required ? "#fff3e0" : C.bg, borderRadius: 8, border: `1px solid ${draft.required ? C.accent : C.border}`, transition: "all .15s" }}>
                <input type="checkbox" checked={!!draft.required} onChange={e => update("required", e.target.checked)} style={{ width: 16, height: 16, accentColor: C.accent }} />
                <div>
                  <div style={{ fontWeight: 600, fontSize: 13, color: draft.required ? C.accent : C.text }}>⚠️ Requerido para avanzar</div>
                  <div style={{ fontSize: 11, color: C.muted }}>El usuario debe hacer clic antes de pasar al siguiente paso</div>
                </div>
              </label>
            </Field>
          </>
        )}

        {/* Step */}
        {draft.type === "step" && (
          <>
            <Field>
              <Label>Título del paso</Label>
              <input value={draft.title || ""} onChange={e => update("title", e.target.value)} style={S.input} placeholder="Ej: Configuración inicial" autoFocus />
            </Field>
            <Field mb={0}>
              <Label>Descripción (opcional)</Label>
              <input value={draft.description || ""} onChange={e => update("description", e.target.value)} style={S.input} placeholder="Breve descripción de este paso" />
            </Field>
          </>
        )}

        {/* Table */}
        {draft.type === "table" && (
          <div>
            <Label>Encabezados</Label>
            <div style={{ display: "flex", gap: 6, marginBottom: 12, flexWrap: "wrap" }}>
              {(draft.headers || []).map((h, ci) => (
                <input key={ci} value={h} onChange={e => updateHeader(ci, e.target.value)}
                  style={{ ...S.input, flex: 1, minWidth: 80 }} />
              ))}
            </div>
            <Label>Filas</Label>
            {(draft.rows || []).map((row, ri) => (
              <div key={ri} style={{ display: "flex", gap: 6, marginBottom: 6, alignItems: "center" }}>
                {row.map((cell, ci) => (
                  <input key={ci} value={cell} onChange={e => updateRow(ri, ci, e.target.value)}
                    style={{ ...S.input, flex: 1, minWidth: 60 }} />
                ))}
                <button onClick={() => removeRow(ri)} style={{ ...S.btn(C.danger), padding: "6px 10px" }}>✕</button>
              </div>
            ))}
            <button onClick={addRow} style={{ ...S.btn(C.success), marginTop: 8 }}>+ Agregar fila</button>
          </div>
        )}

        {/* Callout */}
        {draft.type === "callout" && (
          <>
            <Field>
              <Label>Variante</Label>
              <div style={{ display: "flex", gap: 8 }}>
                {[
                  { v: "info",    label: "ℹ️ Info",       bg: "#e3f2fd", border: "#1565c0" },
                  { v: "warning", label: "⚠️ Advertencia", bg: "#fff3e0", border: "#e65100" },
                  { v: "success", label: "✅ Éxito",       bg: "#e8f5e9", border: "#2e7d32" },
                  { v: "danger",  label: "🚫 Peligro",     bg: "#ffebee", border: "#c62828" },
                ].map(({ v, label, bg, border }) => (
                  <button key={v} onClick={() => update("variant", v)}
                    style={{ flex: 1, padding: "8px 4px", borderRadius: 8, border: `2px solid ${draft.variant === v ? border : C.border}`, background: draft.variant === v ? bg : C.white, fontSize: 11, cursor: "pointer", fontWeight: draft.variant === v ? 700 : 400 }}>
                    {label}
                  </button>
                ))}
              </div>
            </Field>
            <Field>
              <Label>Contenido</Label>
              <textarea value={draft.content || ""} onChange={e => update("content", e.target.value)} rows={3} style={{ ...S.input, resize: "vertical" }} autoFocus />
            </Field>
          </>
        )}

        {/* Quote */}
        {draft.type === "quote" && (
          <>
            <Field>
              <Label>Cita</Label>
              <textarea value={draft.content || ""} onChange={e => update("content", e.target.value)} rows={4} style={{ ...S.input, resize: "vertical", fontStyle: "italic" }} autoFocus />
            </Field>
            <Field mb={0}>
              <Label>Atribución (opcional)</Label>
              <input value={draft.attribution || ""} onChange={e => update("attribution", e.target.value)} style={S.input} placeholder="Autor, fuente..." />
            </Field>
          </>
        )}

        {/* Code */}
        {draft.type === "code" && (
          <>
            <Field>
              <Label>Lenguaje</Label>
              <input value={draft.language || ""} onChange={e => update("language", e.target.value)} style={{ ...S.input, width: 160 }} placeholder="javascript, python, sql…" />
            </Field>
            <Field mb={0}>
              <Label>Código</Label>
              <textarea value={draft.content || ""} onChange={e => update("content", e.target.value)} rows={10}
                style={{ ...S.input, resize: "vertical", fontFamily: "'Cascadia Code','Fira Code',Consolas,monospace", fontSize: 12, background: "#1e2733", color: "#e2e8f0", border: "none", borderRadius: 8 }}
                autoFocus spellCheck={false} />
            </Field>
          </>
        )}

        <div style={{ display: "flex", gap: 10, justifyContent: "flex-end", marginTop: 24, paddingTop: 16, borderTop: `1px solid ${C.border}` }}>
          <button onClick={onClose} style={S.btn("#888")}>Cancelar</button>
          <button onClick={() => onSave(draft)} style={S.btn(C.primary)}>💾 Guardar</button>
        </div>
      </div>
    </div>
  )
}

// ── makeDefault ───────────────────────────────────────────────────────────────
function makeDefault(type) {
  const base = { id: crypto.randomUUID(), type, page: 1 }
  if (type === "table")   return { ...base, headers: ["Columna 1", "Columna 2", "Columna 3"], rows: [["", "", ""], ["", "", ""]] }
  if (type === "button")  return { ...base, label: "Haz clic aquí", href: "#", hrefType: "url" }
  if (type === "divider") return base
  if (type === "image")   return { ...base, content: "", filename: "" }
  if (type === "video")   return { ...base, src: "", srcType: "url", caption: "" }
  if (type === "callout") return { ...base, variant: "info", content: "" }
  if (type === "quote")   return { ...base, content: "", attribution: "" }
  if (type === "code")    return { ...base, content: "", language: "javascript" }
  if (type === "step")    return { ...base, title: "Nuevo paso", description: "" }
  return { ...base, content: "" }
}

// ── Add Block Panel ───────────────────────────────────────────────────────────
function AddBlockPanel({ onAdd, onAddAndEdit }) {
  const sections = [
    {
      label: "Texto",
      items: [
        { type: "h1",     icon: "H1", label: "Título 1" },
        { type: "h2",     icon: "H2", label: "Título 2" },
        { type: "h3",     icon: "H3", label: "Título 3" },
        { type: "text",   icon: "¶",  label: "Párrafo" },
        { type: "bullet", icon: "•",  label: "Lista" },
      ],
    },
    {
      label: "Contenido",
      items: [
        { type: "table",   icon: "⊞", label: "Tabla" },
        { type: "image",   icon: "🖼", label: "Imagen",   openEdit: true },
        { type: "video",   icon: "▶", label: "Video",    openEdit: true },
        { type: "callout", icon: "📢", label: "Callout" },
        { type: "quote",   icon: "❝", label: "Cita" },
        { type: "code",    icon: "⌨", label: "Código" },
      ],
    },
    {
      label: "Elementos",
      items: [
        { type: "button",     icon: "⬜", label: "Botón" },
        { type: "annotation", icon: "💬", label: "Anotación" },
        { type: "divider",    icon: "—",  label: "Separador" },
        { type: "step",       icon: "➡️", label: "Paso" },
      ],
    },
  ]

  return (
    <div>
      {sections.map(({ label, items }) => (
        <div key={label}>
          <SectionHeader>{label}</SectionHeader>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {items.map(({ type, icon, label: lbl, openEdit }) => (
              <button
                key={type}
                onClick={() => {
                  const b = makeDefault(type)
                  onAdd(b)
                  if (openEdit) onAddAndEdit(b)
                }}
                title={lbl}
                style={{
                  ...S.btn(C.primaryLight, C.primary),
                  flexDirection: "column",
                  padding: "8px 10px",
                  fontSize: 10,
                  gap: 3,
                  minWidth: 52,
                }}
              >
                <span style={{ fontSize: 18, lineHeight: 1 }}>{icon}</span>
                <span style={{ fontSize: 10 }}>{lbl}</span>
              </button>
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}

// ── AI Section Generator ──────────────────────────────────────────────────────
async function generateAISection(prompt, existingBlocks) {
  const context = existingBlocks
    .filter(b => b.type !== "image")
    .slice(0, 10)
    .map(b => `[${b.type}] ${b.content || (b.headers || []).join(", ")}`)
    .join("\n")

  const res = await fetch(`${API}/ai-generate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt, context }),
  }).catch(() => null)

  if (!res || !res.ok) {
    return [
      { id: crypto.randomUUID(), type: "h2", page: 1, content: prompt },
      { id: crypto.randomUUID(), type: "text", page: 1, content: "(Sección generada por IA — edita este contenido)" },
    ]
  }
  return res.json()
}

// ── Main App ──────────────────────────────────────────────────────────────────
export default function App() {
  const [blocks, setBlocks] = useState([])
  const [selectedId, setSelectedId] = useState(null)
  const [editingBlock, setEditingBlock] = useState(null)
  const [loading, setLoading] = useState(false)
  const [status, setStatus] = useState("")
  const [docTitle, setDocTitle] = useState("Documento")
  const [aiPrompt, setAiPrompt] = useState("")
  const [aiLoading, setAiLoading] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [showUpload, setShowUpload] = useState(true)
  const fileRef = useRef()
  const dragId = useRef(null)

  // Auto-dismiss status after 3 seconds
  useEffect(() => {
    if (!status) return
    const t = setTimeout(() => setStatus(""), 3000)
    return () => clearTimeout(t)
  }, [status])

  // ── Upload ──────────────────────────────────────────────────────────────────
  const handleUpload = async (file) => {
    if (!file) return
    setUploading(true)
    setStatus("Extrayendo contenido…")
    const fd = new FormData()
    fd.append("file", file)
    try {
      const res = await fetch(`${API}/extract`, { method: "POST", body: fd })
      if (!res.ok) throw new Error(await res.text())
      const data = await res.json()
      setBlocks(data.blocks)
      setDocTitle(data.filename?.replace(/\.\w+$/, "") || "Documento")
      setShowUpload(false)
      setStatus(`✅ ${data.blocks.length} bloques extraídos`)
    } catch (e) {
      setStatus(`❌ Error: ${e.message}`)
    } finally {
      setUploading(false)
    }
  }

  // ── Block ops ───────────────────────────────────────────────────────────────
  const updateBlock = (id, updated) => {
    setBlocks(bs => bs.map(b => b.id === id ? { ...b, ...updated } : b))
  }

  const deleteBlock = (id) => {
    setBlocks(bs => bs.filter(b => b.id !== id))
    setSelectedId(null)
  }

  const moveBlock = (id, dir) => {
    setBlocks(bs => {
      const idx = bs.findIndex(b => b.id === id)
      if (idx < 0) return bs
      const newIdx = idx + dir
      if (newIdx < 0 || newIdx >= bs.length) return bs
      const arr = [...bs]
      ;[arr[idx], arr[newIdx]] = [arr[newIdx], arr[idx]]
      return arr
    })
  }

  const addBlock = (block, afterId = null) => {
    setBlocks(bs => {
      if (afterId === null) return [...bs, block]
      const idx = bs.findIndex(b => b.id === afterId)
      if (idx < 0) return [...bs, block]
      const arr = [...bs]
      arr.splice(idx + 1, 0, block)
      return arr
    })
  }

  const duplicateBlock = (id) => {
    setBlocks(bs => {
      const idx = bs.findIndex(b => b.id === id)
      if (idx < 0) return bs
      const clone = { ...bs[idx], id: crypto.randomUUID() }
      const arr = [...bs]
      arr.splice(idx + 1, 0, clone)
      return arr
    })
    setStatus("📋 Bloque duplicado")
  }

  // ── AI Generate ──────────────────────────────────────────────────────────────
  const handleAI = async () => {
    if (!aiPrompt.trim()) return
    setAiLoading(true)
    const newBlocks = await generateAISection(aiPrompt, blocks)
    newBlocks.forEach(b => addBlock(b, selectedId))
    setAiPrompt("")
    setAiLoading(false)
    setStatus("✅ Sección IA agregada")
  }

  // ── Export ZIP ──────────────────────────────────────────────────────────────
  const handleExport = async () => {
    setLoading(true)
    setStatus("Generando ZIP…")
    try {
      const res = await fetch(`${API}/export-zip`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ blocks, title: docTitle }),
      })
      if (!res.ok) throw new Error(await res.text())
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement("a")
      a.href = url
      a.download = `${docTitle.replace(/\s+/g, "_")}.zip`
      a.click()
      URL.revokeObjectURL(url)
      setStatus("✅ ZIP descargado")
    } catch (e) {
      setStatus(`❌ ${e.message}`)
    } finally {
      setLoading(false)
    }
  }

  // ── Drag & Drop ──────────────────────────────────────────────────────────────
  const onDragStart = (id) => { dragId.current = id }
  const onDrop = (targetId) => {
    if (!dragId.current || dragId.current === targetId) return
    setBlocks(bs => {
      const fromIdx = bs.findIndex(b => b.id === dragId.current)
      const toIdx = bs.findIndex(b => b.id === targetId)
      if (fromIdx < 0 || toIdx < 0) return bs
      const arr = [...bs]
      const [moved] = arr.splice(fromIdx, 1)
      arr.splice(toIdx, 0, moved)
      return arr
    })
    dragId.current = null
  }

  // ── Render ──────────────────────────────────────────────────────────────────
  return (
    <div style={{ minHeight: "100vh", background: C.bg, fontFamily: "'Segoe UI', Arial, sans-serif" }}>

      {/* Topbar */}
      <div style={{
        background: "linear-gradient(135deg, #1a4a8a 0%, #0f3266 100%)",
        color: "#fff", padding: "10px 24px",
        display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap",
        boxShadow: "0 2px 12px rgba(0,0,0,.2)", position: "sticky", top: 0, zIndex: 200,
      }}>
        <div style={{ display: "flex", flexDirection: "column", lineHeight: 1.2, marginRight: 4 }}>
          <span style={{ fontWeight: 700, fontSize: 18, letterSpacing: "-0.5px" }}>✦ DocEditor</span>
          <span style={{ fontSize: 10, color: "rgba(255,255,255,.55)", letterSpacing: ".3px" }}>Editor de documentos</span>
        </div>
        <input
          value={docTitle}
          onChange={e => setDocTitle(e.target.value)}
          style={{ ...S.input, width: 280, background: "rgba(255,255,255,.15)", color: "#fff", border: "1px solid rgba(255,255,255,.3)", fontWeight: 600 }}
          placeholder="Título del documento"
        />
        <div style={{ marginLeft: "auto", display: "flex", gap: 8, alignItems: "center" }}>
          {status && (
            <span style={{ fontSize: 12, color: "rgba(255,255,255,.85)", background: "rgba(255,255,255,.1)", padding: "4px 10px", borderRadius: 6 }}>
              {status}
            </span>
          )}
          <button onClick={() => setShowUpload(v => !v)} style={S.btn("rgba(255,255,255,.2)")}>
            📂 {showUpload ? "Ocultar" : "Cargar archivo"}
          </button>
          {blocks.length > 0 && (
            <button onClick={handleExport} disabled={loading} style={S.btn(C.accent, "#000")}>
              {loading ? "⏳ Exportando…" : "📦 Exportar ZIP"}
            </button>
          )}
        </div>
      </div>

      {/* Upload panel */}
      {showUpload && (
        <div style={{ background: C.white, borderBottom: `1px solid ${C.border}`, padding: "20px 24px" }}>
          <div
            onClick={() => fileRef.current.click()}
            onDragOver={e => e.preventDefault()}
            onDrop={e => { e.preventDefault(); handleUpload(e.dataTransfer.files[0]) }}
            style={{
              border: `2px dashed ${C.border}`, borderRadius: 10, padding: "32px 20px",
              textAlign: "center", cursor: "pointer", maxWidth: 520, margin: "0 auto",
              background: C.primaryLight, transition: "border-color .15s",
            }}
          >
            <div style={{ fontSize: 40, marginBottom: 8 }}>📤</div>
            <p style={{ fontWeight: 700, color: C.primary, marginBottom: 4 }}>
              {uploading ? "Procesando…" : "Arrastra tu PDF o DOCX aquí"}
            </p>
            <p style={{ fontSize: 12, color: C.muted }}>o haz clic para seleccionar</p>
            <input ref={fileRef} type="file" accept=".pdf,.docx" hidden onChange={e => handleUpload(e.target.files[0])} />
          </div>
        </div>
      )}

      {/* Empty state */}
      {blocks.length === 0 && !showUpload && (
        <div style={{ display: "flex", alignItems: "center", justifyContent: "center", minHeight: "60vh" }}>
          <div style={{
            background: C.white, borderRadius: 16, padding: "48px 40px",
            boxShadow: "0 4px 24px rgba(0,0,0,.08)", textAlign: "center", maxWidth: 380,
          }}>
            <div style={{ fontSize: 48, marginBottom: 16 }}>📋</div>
            <h2 style={{ color: C.primary, marginBottom: 8, fontSize: 20 }}>Documento vacío</h2>
            <p style={{ color: C.muted, fontSize: 14, lineHeight: 1.6, marginBottom: 24 }}>
              Sube un archivo PDF o DOCX, o agrega bloques manualmente
            </p>
            <button onClick={() => setShowUpload(true)} style={{ ...S.btn(C.primary), justifyContent: "center", width: "100%" }}>
              📂 Cargar archivo
            </button>
          </div>
        </div>
      )}

      {/* Main layout */}
      {blocks.length > 0 && (
        <div style={{ display: "flex", gap: 0, maxWidth: 1400, margin: "0 auto" }}>

          {/* Sidebar */}
          <aside style={{
            width: 270, background: C.white, borderRight: `1px solid ${C.border}`,
            padding: "16px 14px", position: "sticky", top: 60,
            height: "calc(100vh - 60px)", overflowY: "auto", flexShrink: 0,
          }}>
            <SectionHeader>Agregar bloque</SectionHeader>
            <AddBlockPanel
              onAdd={(b) => { addBlock(b, selectedId); setSelectedId(b.id) }}
              onAddAndEdit={(b) => setEditingBlock({ ...b })}
            />

            <SectionHeader>Asistente IA</SectionHeader>
            <textarea
              value={aiPrompt}
              onChange={e => setAiPrompt(e.target.value)}
              rows={4}
              placeholder="Ej: Genera una sección de conclusiones con viñetas"
              style={{ ...S.input, resize: "vertical", marginBottom: 8 }}
            />
            <button onClick={handleAI} disabled={aiLoading} style={{ ...S.btn(C.accent, "#000"), width: "100%" }}>
              {aiLoading ? "⏳ Generando…" : "✨ Generar sección"}
            </button>

            <div style={{ marginTop: 16, padding: "10px 12px", background: C.primaryLight, borderRadius: 8 }}>
              <p style={{ fontSize: 11, color: C.muted, margin: 0 }}>
                <strong style={{ color: C.primary }}>{blocks.length}</strong> bloques · Haz clic en un bloque para seleccionarlo y arrastra para reordenar
              </p>
              {blocks.some(b => b.type === "step") && (
                <div style={{ marginTop: 8, padding: "8px 12px", background: "#e8f5e9", borderRadius: 8, border: "1px solid #c8e6c9" }}>
                  <div style={{ fontSize: 11, fontWeight: 700, color: "#2e7d32", marginBottom: 2 }}>✅ Modo Guía activo</div>
                  <div style={{ fontSize: 11, color: "#4caf50" }}>{blocks.filter(b => b.type === "step").length} pasos · El ZIP se exportará como guía interactiva</div>
                </div>
              )}
            </div>
          </aside>

          {/* Document canvas */}
          <main style={{
            flex: 1, padding: "32px 48px 80px", maxWidth: 860, margin: "0 auto",
            background: C.white,
            boxShadow: "inset 0 0 0 1px rgba(0,0,0,.06)",
          }}>
            {(() => {
              // Calculate step numbers for display
              let stepCounter = 0
              const blocksWithStepNums = blocks.map(b => {
                if (b.type === "step") {
                  stepCounter++
                  return { ...b, stepNum: stepCounter }
                }
                return b
              })
              return blocksWithStepNums
            })().map((block) => (
              <div
                key={block.id}
                draggable
                onDragStart={() => onDragStart(block.id)}
                onDragOver={e => e.preventDefault()}
                onDrop={() => onDrop(block.id)}
                style={{ opacity: dragId.current === block.id ? 0.5 : 1 }}
              >
                <BlockView
                  block={block}
                  selected={selectedId === block.id}
                  onSelect={setSelectedId}
                  onEdit={() => setEditingBlock({ ...block })}
                  onDelete={() => deleteBlock(block.id)}
                  onMoveUp={() => moveBlock(block.id, -1)}
                  onMoveDown={() => moveBlock(block.id, 1)}
                  onDuplicate={() => duplicateBlock(block.id)}
                />
              </div>
            ))}
          </main>
        </div>
      )}

      {/* Edit Modal */}
      {editingBlock && (
        <EditModal
          block={editingBlock}
          onSave={(updated) => {
            updateBlock(updated.id, updated)
            setEditingBlock(null)
          }}
          onClose={() => setEditingBlock(null)}
        />
      )}
    </div>
  )
}
