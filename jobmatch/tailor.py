"""Adapta la hoja de vida a cada oferta (sin inventar nada) y la exporta a DOCX y Markdown."""
import json
import re
from pathlib import Path

from .matcher import has_term, trim

TAILOR_SYSTEM = """Eres un experto en hojas de vida y sistemas ATS. Adaptas una hoja de vida REAL a una oferta.

REGLAS ESTRICTAS (son obligatorias):
1. NO inventes experiencia, empresas, cargos, fechas, títulos, certificaciones, cifras ni habilidades.
   Solo puedes usar información que aparece en la hoja de vida original.
2. SÍ puedes: reordenar secciones y viñetas, reescribir con verbos de acción, priorizar lo relevante,
   usar la terminología de la oferta cuando describe algo que el candidato SÍ hizo, resumir o quitar lo irrelevante.
3. Si la oferta pide algo que el candidato no tiene, NO lo agregues; ponlo en "brechas".
4. Escribe en el idioma indicado. Formato apto para ATS (sin tablas ni gráficos)."""

TAILOR_USER = """IDIOMA DE SALIDA: {lang}

HOJA DE VIDA ORIGINAL:
<cv>
{cv}
</cv>

OFERTA: {title} — {company} ({kind})
<oferta>
{desc}
</oferta>

ANÁLISIS PREVIO: {analysis}

Devuelve este JSON:
{{
  "nombre": "...",
  "titular": "titular profesional alineado a la oferta (verdadero)",
  "contacto": "email | teléfono | ciudad | LinkedIn/GitHub (solo lo que está en el CV)",
  "resumen": "3-4 líneas enfocadas en esta oferta",
  "habilidades": ["ordenadas por relevancia para la oferta, solo las que tiene"],
  "experiencia": [{{"cargo": "", "empresa": "", "fechas": "", "logros": ["viñetas reescritas"]}}],
  "proyectos": [{{"nombre": "", "descripcion": "", "tecnologias": ""}}],
  "educacion": [{{"titulo": "", "institucion": "", "fechas": ""}}],
  "certificaciones": ["..."],
  "idiomas": ["..."],
  "cambios_realizados": ["qué ajustaste y por qué"],
  "brechas": ["requisitos de la oferta que no cubre; cómo prepararse"]{letter_field}
}}"""

LETTER_FIELD = """,
  "carta_presentacion": "carta breve (máx 200 palabras) o propuesta si es freelance, en el idioma de salida, sin inventar"
"""

LANG_NAMES = {"es": "español", "en": "inglés (English)"}


ONE_PAGE = """
LONGITUD: la hoja de vida debe caber en UNA página. Máximo 6 viñetas en el cargo más reciente y 3 en los
anteriores, cada viñeta de 1 a 2 líneas, resumen de máximo 3 líneas y habilidades sin repetir. Prioriza lo
que pide la oferta y quita lo demás."""


def tailor_cv(llm, cv_text, job, analysis, lang="es", letter=True, one_page=False):
    def demo():
        lines = [l.strip() for l in cv_text.splitlines() if l.strip()]
        return {"nombre": lines[0] if lines else "", "titular": job.title, "contacto": "",
                "resumen": "Versión DEMO: configura un proveedor LLM para obtener la adaptación real.",
                "habilidades": analysis.get("habilidades_que_coinciden", []),
                "experiencia": [], "proyectos": [], "educacion": [], "certificaciones": [], "idiomas": [],
                "texto_original": lines[1:],
                "cambios_realizados": ["Ninguno (modo demo)"], "brechas": [],
                "carta_presentacion": "(modo demo)" if letter else ""}

    user = TAILOR_USER.format(
        lang=LANG_NAMES.get(lang, lang), cv=trim(cv_text, 15000), title=job.title, company=job.company,
        kind=job.kind, desc=trim(job.description, 7000),
        analysis=json.dumps({k: analysis.get(k) for k in
                             ("habilidades_que_coinciden", "requisitos_faltantes", "palabras_clave_ats")},
                            ensure_ascii=False),
        letter_field=LETTER_FIELD if letter else "")
    system = TAILOR_SYSTEM + (ONE_PAGE if one_page else "")
    cv = llm.chat_json(system, user, fallback=demo, max_tokens=6000)
    cv["advertencias"] = honesty_check(cv, cv_text)
    return cv


def honesty_check(cv, original):
    """Marca habilidades/empresas de la versión adaptada que no aparecen en el CV original.
    No es perfecto (sinónimos, traducciones), pero sirve de alarma para revisar a mano."""
    warn = []
    for s in cv.get("habilidades", []) or []:
        if s and not has_term(s, original) and not any(has_term(w, original) for w in re.findall(r"[\w+#.]{3,}", s)):
            warn.append(f"Habilidad '{s}' no aparece en tu CV original: verifica que sea cierta")
    for e in cv.get("experiencia", []) or []:
        emp = (e.get("empresa") or "").strip()
        if emp and emp.lower() not in original.lower():
            warn.append(f"Empresa '{emp}' no aparece tal cual en tu CV original: revisa")
    return warn


# ---------------------------------------------------------------- exportar
def slug(s, n=60):
    s = re.sub(r"[^\w\s-]", "", s.lower(), flags=re.UNICODE)
    return re.sub(r"[\s_-]+", "_", s).strip("_")[:n] or "oferta"


T = {"es": dict(resumen="Perfil profesional", hab="Habilidades", exp="Experiencia", proy="Proyectos",
                edu="Educación", cert="Certificaciones", idi="Idiomas"),
     "en": dict(resumen="Professional Summary", hab="Skills", exp="Experience", proy="Projects",
                edu="Education", cert="Certifications", idi="Languages")}


def to_markdown(cv, lang="es"):
    t = T.get(lang, T["es"])
    out = [f"# {cv.get('nombre', '')}", f"**{cv.get('titular', '')}**", cv.get("contacto", ""), ""]
    if cv.get("resumen"):
        out += [f"## {t['resumen']}", cv["resumen"], ""]
    if cv.get("habilidades"):
        out += [f"## {t['hab']}", ", ".join(cv["habilidades"]), ""]
    if cv.get("experiencia"):
        out.append(f"## {t['exp']}")
        for e in cv["experiencia"]:
            out.append(f"### {e.get('cargo', '')} — {e.get('empresa', '')} ({e.get('fechas', '')})")
            out += [f"- {l}" for l in e.get("logros", [])]
            out.append("")
    if cv.get("proyectos"):
        out.append(f"## {t['proy']}")
        for p in cv["proyectos"]:
            tec = f" *({p['tecnologias']})*" if p.get("tecnologias") else ""
            out.append(f"- **{p.get('nombre', '')}**: {p.get('descripcion', '')}{tec}")
        out.append("")
    if cv.get("educacion"):
        out.append(f"## {t['edu']}")
        out += [f"- {e.get('titulo', '')} — {e.get('institucion', '')} ({e.get('fechas', '')})"
                for e in cv["educacion"]]
        out.append("")
    for key, label in (("certificaciones", t["cert"]), ("idiomas", t["idi"])):
        if cv.get(key):
            out += [f"## {label}"] + [f"- {x}" for x in cv[key]] + [""]
    if cv.get("texto_original"):
        out += [""] + cv["texto_original"]
    return "\n".join(out).strip() + "\n"


def to_docx(cv, path, lang="es"):
    import docx
    from docx.shared import Pt

    t = T.get(lang, T["es"])
    d = docx.Document()
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Calibri", Pt(10.5)
    for sec in d.sections:
        sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Pt(50)

    d.add_heading(cv.get("nombre", ""), level=0)
    if cv.get("titular"):
        d.add_paragraph().add_run(cv["titular"]).bold = True
    if cv.get("contacto"):
        d.add_paragraph(cv["contacto"])

    def section(title):
        d.add_heading(title, level=1)

    if cv.get("resumen"):
        section(t["resumen"]); d.add_paragraph(cv["resumen"])
    if cv.get("habilidades"):
        section(t["hab"]); d.add_paragraph(", ".join(cv["habilidades"]))
    if cv.get("experiencia"):
        section(t["exp"])
        for e in cv["experiencia"]:
            p = d.add_paragraph()
            p.add_run(f"{e.get('cargo', '')} — {e.get('empresa', '')}").bold = True
            p.add_run(f"   {e.get('fechas', '')}").italic = True
            for l in e.get("logros", []):
                d.add_paragraph(l, style="List Bullet")
    if cv.get("proyectos"):
        section(t["proy"])
        for pr in cv["proyectos"]:
            p = d.add_paragraph(style="List Bullet")
            p.add_run(pr.get("nombre", "") + ": ").bold = True
            p.add_run(pr.get("descripcion", ""))
            if pr.get("tecnologias"):
                p.add_run(f" ({pr['tecnologias']})").italic = True
    if cv.get("educacion"):
        section(t["edu"])
        for e in cv["educacion"]:
            d.add_paragraph(f"{e.get('titulo', '')} — {e.get('institucion', '')} ({e.get('fechas', '')})",
                            style="List Bullet")
    for key, label in (("certificaciones", t["cert"]), ("idiomas", t["idi"])):
        if cv.get(key):
            section(label)
            for x in cv[key]:
                d.add_paragraph(x, style="List Bullet")
    for l in cv.get("texto_original", []):
        d.add_paragraph(l)
    d.save(str(path))


def save_outputs(cv, job, analysis, folder: Path, lang="es", latex_cfg=None):
    folder.mkdir(parents=True, exist_ok=True)
    base = f"{analysis['puntaje']:02d}_{slug(job.company, 25)}_{slug(job.title, 40)}"
    docx_path = folder / f"{base}.docx"
    md_path = folder / f"{base}.md"
    to_docx(cv, docx_path, lang)

    tex_path = pdf_path = None
    latex_cfg = latex_cfg or {}
    if latex_cfg.get("activar"):
        from .latex_export import compile_pdf, to_latex
        tex_path = folder / f"{base}.tex"
        tex_path.write_text(to_latex(cv, lang, latex_cfg.get("fuente", "fontin"),
                                     f"{job.title} — {job.company}"), encoding="utf-8")
        if latex_cfg.get("compilar"):
            pdf_path, pages, err = compile_pdf(tex_path)
            if err:
                cv.setdefault("advertencias", []).append(f"PDF no generado: {err}")
            elif pages and pages > 1:
                cv.setdefault("advertencias", []).append(
                    f"El PDF quedó de {pages} páginas: recorta viñetas en {tex_path.name}")

    notes = [to_markdown(cv, lang), "\n---\n", f"Oferta: {job.title} — {job.company}", f"Enlace: {job.url}",
             f"Compatibilidad: {analysis['puntaje']}/100 · {analysis.get('veredicto', '')}"]
    for title, key in (("Cambios realizados", "cambios_realizados"), ("Brechas", "brechas"),
                       ("⚠ Revisar (posible información no presente en tu CV)", "advertencias")):
        if cv.get(key):
            notes += [f"\n## {title}"] + [f"- {x}" for x in cv[key]]
    md_path.write_text("\n".join(notes), encoding="utf-8")

    letter_path = None
    if cv.get("carta_presentacion"):
        letter_path = folder / f"{base}_carta.txt"
        letter_path.write_text(cv["carta_presentacion"], encoding="utf-8")
    return {"docx": str(docx_path), "md": str(md_path), "carta": str(letter_path) if letter_path else "",
            "tex": str(tex_path) if tex_path else "", "pdf": str(pdf_path) if pdf_path else ""}
