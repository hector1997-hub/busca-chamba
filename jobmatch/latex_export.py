"""Exporta el CV adaptado a LaTeX con la plantilla Plasmati (la misma de la hoja de vida original)
y, si se pide, lo compila a PDF con XeLaTeX.

La plantilla ya viene ajustada para ATS: sin ligaduras, sin cortar palabras con guion
y con las habilidades como texto (no como tabla)."""
import re
import shutil
import subprocess
from pathlib import Path

SECTIONS = {
    "es": dict(resumen="Perfil Profesional", exp="Experiencia Laboral", proy="Proyectos",
               edu="Educación", hab="Habilidades", cert="Certificaciones", idi="Idiomas", en=" en "),
    "en": dict(resumen="Professional Summary", exp="Experience", proy="Projects",
               edu="Education", hab="Skills", cert="Certifications", idi="Languages", en=" at "),
}

FONTS = {
    # Fontin: la fuente de la plantilla original (debe estar instalada en el sistema)
    "fontin": r"""\setmainfont{Fontin-Regular.otf}[
BoldFont       = Fontin-Bold.otf ,
ItalicFont     = Fontin-Italic.otf ,
SmallCapsFont  = Fontin-SmallCaps.otf ]""",
    # default: Latin Modern, viene con cualquier instalación de LaTeX
    "default": "",
}

PREAMBLE = r"""%% Generado por JobMatch: hoja de vida adaptada a "{oferta}"
%% Revísala antes de enviarla. Compila con XeLaTeX.
\documentclass[a4paper,10pt]{{article}}

\usepackage{{fontspec}}
\defaultfontfeatures{{Mapping=tex-text, Ligatures=NoCommon}}
{font}

\usepackage{{xunicode,xltxtra,url,parskip}}
\usepackage[usenames,dvipsnames]{{xcolor}}
\usepackage[big]{{layaureo}}
\usepackage{{enumitem}}
\usepackage{{hyperref}}

\definecolor{{linkcolour}}{{rgb}}{{0,0.2,0.6}}
\hypersetup{{colorlinks, breaklinks, urlcolor=linkcolour, linkcolor=linkcolour}}

\usepackage{{titlesec}}
\titleformat{{\section}}{{\Large\scshape\raggedright}}{{}}{{0em}}{{}}[\titlerule]
\titlespacing{{\section}}{{0pt}}{{3pt}}{{3pt}}

\setlist[itemize]{{leftmargin=1.1em, nosep, label=\textbullet}}

% Sin cortar palabras con guion (los ATS no reconocen palabras partidas)
\hyphenpenalty=10000
\exhyphenpenalty=10000
\emergencystretch=3em

% Texto a la derecha (fechas). Si no cabe en la línea, baja a la siguiente, alineado a la derecha.
\newcommand{{\derecha}}[1]{{{{\unskip\nobreak\hfil\penalty50\hskip1.5em\hbox{{}}\nobreak\hfill\mbox{{#1}}\parfillskip=0pt\par}}}}

\begin{{document}}
\pagestyle{{empty}}
"""

_ESC = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
        "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}

EMAIL = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")
URL = re.compile(r"^(https?://)?(www\.)?[\w-]+(\.[\w-]+)+(/\S*)?$")


def esc(text) -> str:
    """Escapa los caracteres especiales de LaTeX."""
    return "".join(_ESC.get(c, c) for c in str(text or ""))


def _href_url(url: str) -> str:
    return url.replace("\\", "").replace("%", r"\%").replace("#", r"\#")


def contact_line(contacto: str) -> str:
    """Convierte 'correo | teléfono | ciudad | LinkedIn: url' en una línea con enlaces."""
    parts = [p.strip() for p in re.split(r"\s*[|·]\s*", contacto or "") if p.strip()]
    out = []
    for p in parts:
        label, value = "", p
        m = re.match(r"^(LinkedIn|GitHub|Web|Portafolio|Portfolio)\s*:\s*(.+)$", p, re.I)
        if m:
            label, value = m.group(1), m.group(2).strip()
        if EMAIL.match(value):
            out.append(rf"\href{{mailto:{_href_url(value)}}}{{{esc(value)}}}")
        elif URL.match(value) and "." in value and not value.replace("+", "").replace(" ", "").isdigit():
            full = value if value.startswith("http") else "https://" + value
            shown = re.sub(r"^https?://(www\.)?", "", value).rstrip("/")
            out.append(rf"\href{{{_href_url(full)}}}{{{esc(shown)}}}")
        else:
            out.append(esc(p if not label else f"{label}: {value}"))
    texts = [o for o in out if not o.startswith(r"\href{http")]
    links = [o for o in out if o.startswith(r"\href{http")]
    return r"\par ".join(r" \,·\, ".join(g) for g in (texts, links) if g)


def to_latex(cv: dict, lang: str = "es", font: str = "fontin", oferta: str = "") -> str:
    t = SECTIONS.get(lang, SECTIONS["es"])
    L = [PREAMBLE.format(font=FONTS.get(font, ""), oferta=oferta.replace("\n", " "))]

    # Nombre: apellidos en versalitas si hay 3 o más palabras, como en la plantilla original
    name = (cv.get("nombre") or "").lstrip("# ").strip()
    words = name.split()
    if len(words) >= 3:
        name_tex = esc(" ".join(words[:-2])) + r" \textsc{" + esc(" ".join(words[-2:])) + "}"
    else:
        name_tex = esc(name)
    L.append(r"{\centering" "\n" rf"{{\Huge {name_tex}}}\par\medskip")
    if cv.get("titular"):
        L.append(rf"{{\large {esc(cv['titular'])}}}\par\smallskip")
    if cv.get("contacto"):
        L.append(contact_line(cv["contacto"]) + r"\par")
    L.append("}\n")

    def section(title):
        L.append(rf"\section{{{title}}}")

    def bullets(items):
        items = [i for i in items or [] if str(i).strip()]
        if items:
            L.append(r"\begin{itemize}")
            L.extend(rf"  \item {esc(i)}" for i in items)
            L.append(r"\end{itemize}")

    if cv.get("resumen"):
        section(t["resumen"])
        L.append(esc(cv["resumen"]) + "\n")

    if cv.get("experiencia"):
        section(t["exp"])
        for e in cv["experiencia"]:
            head = rf"\textbf{{{esc(e.get('cargo', ''))}}}"
            if e.get("empresa"):
                head += t["en"] + rf"\textsc{{{esc(e['empresa'])}}}"
            if e.get("fechas"):
                head += rf"\derecha{{{esc(e['fechas'])}}}"
            L.append(head)
            bullets(e.get("logros"))
            L.append("")

    if cv.get("proyectos"):
        section(t["proy"])
        items = []
        for p in cv["proyectos"]:
            s = rf"\textbf{{{esc(p.get('nombre', ''))}:}} {esc(p.get('descripcion', ''))}"
            if p.get("tecnologias"):
                s += rf" \emph{{({esc(p['tecnologias'])})}}"
            items.append(s)
        L.append(r"\begin{itemize}")
        L += [rf"  \item {s}" for s in items]
        L.append(r"\end{itemize}" "\n")

    if cv.get("educacion"):
        section(t["edu"])
        for e in cv["educacion"]:
            line = esc(e.get("titulo", ""))
            line += rf"\derecha{{{esc(e['fechas'])}}}" if e.get("fechas") else r"\par"
            L.append(line)
            if e.get("institucion"):
                L.append(rf"\vspace{{-\parskip}}\textbf{{{esc(e['institucion'])}}}\par")
        L.append("")

    if cv.get("habilidades"):
        section(t["hab"])
        L.append(r"{\raggedright " + esc(", ".join(cv["habilidades"])) + r"\par}" "\n")

    for key, title in (("certificaciones", t["cert"]), ("idiomas", t["idi"])):
        if cv.get(key):
            section(title)
            L.append(r"{\raggedright " + esc(", ".join(cv[key])) + r"\par}" "\n")

    for line in cv.get("texto_original", []) or []:  # solo en modo demo
        L.append(esc(line) + r"\par")

    L.append(r"\end{document}")
    return "\n".join(L) + "\n"


def compile_pdf(tex_path: Path, timeout: int = 120):
    """Compila con XeLaTeX. Devuelve (ruta_pdf | None, páginas | None, mensaje_error | "")."""
    exe = shutil.which("xelatex")
    if not exe:
        return None, None, "No encontré xelatex: instala MiKTeX o TeX Live, o compila el .tex a mano (Overleaf sirve)."
    tex_path = Path(tex_path)
    try:
        r = subprocess.run([exe, "-interaction=nonstopmode", "-halt-on-error", tex_path.name],
                           cwd=tex_path.parent, capture_output=True, text=True,
                           encoding="utf-8", errors="ignore", timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, None, "XeLaTeX tardó demasiado"
    finally:
        for ext in (".aux", ".out"):
            tex_path.with_suffix(ext).unlink(missing_ok=True)

    pdf = tex_path.with_suffix(".pdf")
    if r.returncode != 0 or not pdf.exists():
        err = next((l for l in r.stdout.splitlines() if l.startswith("!")), "error desconocido")
        return None, None, f"XeLaTeX falló ({err}). Revisa {tex_path.with_suffix('.log').name}"
    tex_path.with_suffix(".log").unlink(missing_ok=True)
    try:
        from pypdf import PdfReader
        pages = len(PdfReader(str(pdf)).pages)
    except Exception:
        pages = None
    return pdf, pages, ""
