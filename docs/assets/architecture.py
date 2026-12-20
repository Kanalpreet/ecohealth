"""Editable source of docs/assets/architecture.svg (README system architecture diagram).

Regenerate from the repository root (Python standard library only; Graphviz is not needed):

    python docs/assets/architecture.py

architecture.png is a 2x raster export of the SVG (any browser screenshot of the SVG works).

Canvas: 1200 x 900. Colours: blue = backend, teal = environmental data, orange = deterministic
risk engine, purple = AI orchestration / models, gray = storage.
"""

from pathlib import Path
from xml.sax.saxutils import escape

W, H = 1200, 900
FONT = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
INK, SUB, LINE = "#1f2933", "#52606d", "#7b8794"

# (container fill, container stroke, inner-box stroke, heading colour)
SLATE = ("#f3f5f8", "#cfd6e0", "#9aa8bb", "#3e4c59")    # client
BLUE = ("#ebf2fb", "#c3d7f0", "#7fa6d6", "#1f4e89")     # backend
TEAL = ("#e7f4f2", "#bfe0da", "#6fb3a8", "#1d6458")     # environmental data / retrieval
ORANGE = ("#fdf1e6", "#f2d3b3", "#e0a467", "#8a4b12")   # deterministic risk engine
PURPLE = ("#f1eefa", "#d8d0f0", "#9d8fd6", "#4b3b8f")   # AI orchestration / models
GRAY = ("#f2f3f5", "#d5d9de", "#a3abb5", "#3e4c59")     # storage

out: list[str] = []


def t(x, y, text, size=12.5, weight=400, fill=SUB, anchor="middle", italic=False):
    style = ' font-style="italic"' if italic else ""
    out.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" font-weight="{weight}" '
               f'fill="{fill}"{style}>{escape(text)}</text>')


def layer(x, y, w, h, pal, title, note=None):
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{pal[0]}" stroke="{pal[1]}" '
               f'stroke-width="1.2"/>')
    t(x + 18, y + 25, title.upper(), size=12, weight=700, fill=pal[3], anchor="start")
    if note:
        t(x + w - 18, y + 25, note, size=11.5, fill=pal[3], anchor="end", italic=True)


def box(x, y, w, h, pal, title, *subs, size=14):
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="#ffffff" stroke="{pal[2]}" '
               f'stroke-width="1.3"/>')
    n = 1 + len(subs)
    top = y + h / 2 - (n - 1) * 8.5 + 5
    t(x + w / 2, top, title, size=size, weight=650, fill=INK)
    for i, s in enumerate(subs, 1):
        t(x + w / 2, top + i * 17, s, size=12)


def chip(x, y, w, text, pal):
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="26" rx="13" fill="#ffffff" stroke="{pal[2]}"/>')
    t(x + w / 2, y + 17.5, text, size=12.5, fill=INK)


def arrow(d, label=None, at=None, dashed=False, anchor="middle", both=False):
    dash = ' stroke-dasharray="6 4"' if dashed else ""
    start = ' marker-start="url(#ah)"' if both else ""
    out.append(f'<path d="{d}" fill="none" stroke="{LINE}" stroke-width="1.6"{dash}{start} marker-end="url(#ah)"/>')
    if label:
        if anchor == "middle":  # white backing so a label sitting on a line stays readable
            out.append(f'<rect x="{at[0] - len(label) * 3.3 - 4}" y="{at[1] - 12}" width="{len(label) * 6.6 + 8}" '
                       'height="16" fill="#ffffff" opacity="0.9"/>')
        t(at[0], at[1], label, size=11.5, fill=SUB, anchor=anchor, italic=True)


# ---- Title ----
t(600, 38, "EcoHealth — System Architecture", size=22, weight=700, fill=INK)
t(600, 62, "Multi-Agent AI, Environmental Intelligence & Personalized Risk Assessment", size=13.5)

# ---- Client ----
layer(30, 84, 1140, 92, SLATE, "Client · React + Vite SPA")
for i, label in enumerate(["Family dashboard", "Home Mode", "Travel Mode", "AI assistant (chat)",
                           "Agent steps replay"]):
    chip(70 + i * 214, 126, 196, label, SLATE)

# ---- Backend ----
layer(30, 214, 1140, 104, BLUE, "Backend · FastAPI")
for i, (title, sub) in enumerate([("Authentication", "JWT · Argon2id"), ("Family & routines", "profiles · conditions"),
                                  ("Environment service", "cached snapshots"), ("Travel service", "multi-stop trips"),
                                  ("REST + SSE API", "risk · advice · chat")]):
    box(46 + i * 225, 248, 207, 56, BLUE, title, sub, size=13.5)

# ---- Middle row: environment | risk engine | AI orchestration ----
layer(30, 358, 350, 282, TEAL, "Environmental data")
box(48, 394, 314, 112, TEAL, "External APIs", "Open-Meteo: weather, air quality,", "elevation, climate normals",
    "OpenAQ v3 stations · OSM Overpass")
box(48, 520, 314, 104, TEAL, "Grid-cell cache", "0.05° cells per provider · TTLs",
    "live · cache · stale on provider error")

layer(410, 358, 360, 282, ORANGE, "Deterministic risk engine", "Python, no LLM")
for i, (title, sub) in enumerate([("Environmental factors", "AQI · heat · cold · UV · altitude"),
                                  ("Personal modifiers", "age · sensitivity · conditions"),
                                  ("Climate Health Score", "0–100 · 5 levels · hourly windows"),
                                  ("Explanations", "factor breakdown · missing data reported")]):
    box(428, 392 + i * 61, 324, 52, ORANGE, title, sub, size=13.5)

layer(800, 358, 370, 282, PURPLE, "AI orchestration · LangGraph")
box(818, 392, 334, 54, PURPLE, "Supervisor", "routes only to the specialists needed", size=14)
for i, name in enumerate(["Environment", "Activity", "Research", "Travel"]):
    col, row = i % 2, i // 2
    box(818 + col * 172, 462 + row * 50, 162, 40, PURPLE, name, size=13.5)
box(818, 570, 162, 54, PURPLE, "Shared state", "AgentState", size=13.5)
box(990, 570, 162, 54, PURPLE, "Writer", "tool results only", size=13.5)

# ---- Bottom row: storage | retrieval | models & verification ----
layer(30, 680, 350, 196, GRAY, "Database")
box(48, 716, 314, 144, GRAY, "Supabase PostgreSQL", "SQLAlchemy 2 · Alembic", "users · family · routines · trips",
    "env_cache · agent runs · alerts", "chat · memories · AI usage")

layer(410, 680, 360, 196, TEAL, "Retrieval · hybrid RAG")
box(428, 716, 324, 52, TEAL, "53 knowledge cards", "summaries of named health sources", size=13.5)
chip(428, 782, 100, "FastEmbed", TEAL)
chip(538, 782, 100, "ChromaDB", TEAL)
chip(648, 782, 104, "BM25", TEAL)
t(590, 838, "reciprocal rank fusion · filters by topic and condition", size=12)
t(590, 858, "optional web search (Tavily) for travel chat", size=11.5, italic=True)

layer(800, 680, 370, 196, PURPLE, "Models & verification")
box(818, 716, 334, 46, PURPLE, "Groq GPT-OSS 120B / 20B", "→ Gemini → Ollama fallback", size=13.5)
box(818, 772, 162, 46, PURPLE, "Safety rules", "deterministic", size=13.5)
box(990, 772, 162, 46, PURPLE, "LLM verifier", "≤ 2 revisions", size=13.5)
box(818, 828, 334, 36, PURPLE, "Final guidance  ·  or template fallback", size=13)

# ---- Arrows ----
arrow("M600 176 V214", "HTTPS · JWT · SSE", (612, 200), anchor="start", both=True)
arrow("M213 318 V358", "fetch", (222, 342), anchor="start")
arrow("M590 318 V358", "risk requests", (600, 342), anchor="start")
arrow("M985 318 V358", "agent runs", (995, 342), anchor="start")
arrow("M362 572 H410", "snapshot", (386, 566))
arrow("M818 482 H770")
t(794, 474, "tools", size=11.5, italic=True)
arrow("M205 640 V680", "store", (214, 664), anchor="start")
arrow("M818 532 H785 V742 H752", "search", (785, 664), anchor="middle")
arrow("M1071 640 V680")
arrow("M1170 846 H1186 V276 H1170", None, dashed=True)
out.append(f'<text x="1198" y="560" transform="rotate(90 1198 560)" text-anchor="middle" '
           f'font-size="11.5" font-style="italic" fill="{SUB}">guidance + sources</text>')

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W + 20} {H}" width="{W + 20}" height="{H}" '
       f'font-family="{FONT}" role="img" aria-labelledby="title desc">'
       '<title id="title">EcoHealth system architecture</title>'
       '<desc id="desc">React client; FastAPI backend; environmental data with grid-cell cache; deterministic '
       'risk engine; LangGraph supervisor with four specialists, shared state and writer; hybrid retrieval over 53 '
       'knowledge cards; Groq models with safety rules, LLM verifier and template fallback; Supabase PostgreSQL.'
       '</desc>'
       '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
       f'orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="{LINE}"/></marker></defs>'
       f'<rect width="{W + 20}" height="{H}" fill="#ffffff"/>' + "".join(out) + "</svg>\n")
Path(__file__).with_name("architecture.svg").write_text(svg, encoding="utf-8")
print("wrote", Path(__file__).with_name("architecture.svg"))
