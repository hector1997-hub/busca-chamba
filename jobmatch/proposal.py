"""Propuestas para proyectos freelance: plan por hitos, estimación de horas y precio,
preguntas para el cliente y mensaje listo para pegar en la plataforma.

El LLM estima el trabajo (hitos y horas); el PRECIO lo calcula el código con tu tarifa,
y se compara con el presupuesto del cliente. Nada se envía automáticamente."""
import json
import math
from pathlib import Path

from .matcher import has_term, trim

PROP_SYSTEM = """Eres un freelancer experto que redacta propuestas ganadoras en plataformas como Freelancer, Upwork o Workana.
Reglas:
1. Usa SOLO experiencia, proyectos y habilidades que aparecen en la hoja de vida. No inventes clientes, cifras ni años.
2. Estima horas de forma realista para alguien con el nivel del candidato (incluye pruebas, ajustes y comunicación).
3. El mensaje debe ser específico para ESTE proyecto (nada genérico tipo "I am the best"), corto y profesional.
   Empieza mostrando que entendiste el problema del cliente, no hablando de ti.
4. En el mensaje escribe literalmente los marcadores {PRECIO} y {PLAZO}; el sistema los reemplaza.
5. Si la descripción es ambigua, plantea preguntas concretas en lugar de suponer."""

PROP_USER = """IDIOMA DE SALIDA: {lang}

HOJA DE VIDA DEL FREELANCER:
<cv>
{cv}
</cv>

PROYECTO: {title}
Presupuesto del cliente: {budget}
Habilidades pedidas: {tags}
<proyecto>
{desc}
</proyecto>

ANÁLISIS PREVIO: {analysis}

Devuelve este JSON:
{{
  "entendimiento": "2-3 frases: qué necesita realmente el cliente",
  "enfoque": ["pasos técnicos concretos para resolverlo"],
  "hitos": [{{"nombre": "", "entregable": "", "horas": 0}}],
  "tecnologias": ["..."],
  "experiencia_relevante": ["proyectos/experiencia del CV que demuestran que puede hacerlo"],
  "preguntas_cliente": ["2-4 preguntas que aclaran alcance o requisitos"],
  "supuestos_y_riesgos": ["qué se asume y qué queda fuera del alcance"],
  "alcance_reducido": "si el presupuesto es bajo: versión mínima viable que sí cabe en él",
  "mensaje_propuesta": "mensaje para el cliente, 120-200 palabras, con {{PRECIO}} y {{PLAZO}}"
}}"""

LANG_NAMES = {"es": "español", "en": "inglés (English)", "pt": "portugués"}


def estimate_price(hours, fcfg, job):
    """Precio según tu tarifa y oferta recomendada dentro del rango del cliente."""
    rate = float(fcfg.get("tarifa_hora", 10))
    cur = fcfg.get("moneda", "USD")
    my_price = math.ceil(hours * rate / 5) * 5
    days = max(1, math.ceil(hours / float(fcfg.get("horas_por_dia", 4))))
    b = job.budget or {}
    bmin, bmax = b.get("min"), b.get("max")
    bcur = b.get("currency") or cur
    note = ""
    bid = my_price
    if bmax and bcur == cur:
        if my_price > bmax:
            bid = bmax
            note = (f"Tu precio ({my_price} {cur}) supera el máximo del cliente ({bmax} {cur}). "
                    "Se propone el máximo con alcance reducido, o ajusta tú.")
        elif bmin and my_price < bmin:
            bid = bmin
            note = f"Tu precio quedaba por debajo del mínimo del cliente; se sube a {bmin} {cur}."
    elif bmax:
        note = f"El presupuesto está en {bcur} y tu tarifa en {cur}: revisa la conversión a mano."
    if job.hourly:
        bid_text = f"{rate:g} {cur}/hora (≈{hours:g} h)"
    else:
        bid_text = f"{bid:g} {cur}"
    return {"horas": hours, "tarifa": rate, "moneda": cur, "precio_tarifa": my_price,
            "oferta": bid, "oferta_texto": bid_text, "dias": days,
            "presupuesto_cliente": job.salary, "nota": note}


def build_proposal(llm, cv_text, job, analysis, fcfg, lang="es"):
    def demo():
        hits = analysis.get("habilidades_que_coinciden", [])
        return {"entendimiento": f"(demo) El cliente necesita: {job.title}.",
                "enfoque": ["Revisar requisitos", "Desarrollar", "Probar y entregar"],
                "hitos": [{"nombre": "Análisis", "entregable": "Plan", "horas": 2},
                          {"nombre": "Desarrollo", "entregable": "Versión funcional", "horas": 10},
                          {"nombre": "Pruebas y entrega", "entregable": "Código + guía", "horas": 3}],
                "tecnologias": hits, "experiencia_relevante": [], "preguntas_cliente": [],
                "supuestos_y_riesgos": [], "alcance_reducido": "",
                "mensaje_propuesta": "(demo) Propuesta por {PRECIO}, entrega en {PLAZO}."}

    user = PROP_USER.format(
        lang=LANG_NAMES.get(lang, lang), cv=trim(cv_text, 12000), title=job.title,
        budget=job.salary or "no indicado", tags=", ".join(job.tags) or "no indicadas",
        desc=trim(job.description, 7000),
        analysis=json.dumps({k: analysis.get(k) for k in ("habilidades_que_coinciden", "requisitos_faltantes")},
                            ensure_ascii=False))
    p = llm.chat_json(PROP_SYSTEM, user, fallback=demo, max_tokens=3500)

    hours = 0.0
    for h in p.get("hitos", []) or []:
        try:
            hours += float(h.get("horas", 0))
        except (TypeError, ValueError):
            pass
    margin = float(fcfg.get("margen_imprevistos", 1.2))
    hours = round(hours * margin, 1)  # colchón para imprevistos
    p["precio"] = estimate_price(hours, fcfg, job)
    p["precio"]["margen"] = margin

    plazo = f"{p['precio']['dias']} días" if lang != "en" else f"{p['precio']['dias']} days"
    msg = p.get("mensaje_propuesta", "")
    p["mensaje_final"] = msg.replace("{PRECIO}", p["precio"]["oferta_texto"]).replace("{PLAZO}", plazo)

    p["advertencias"] = [f"Tecnología '{t}' no aparece en tu CV: asegúrate de dominarla"
                         for t in p.get("tecnologias", []) or [] if t and not has_term(t, cv_text)]
    if p["precio"]["nota"]:
        p["advertencias"].append(p["precio"]["nota"])
    return p


def save_proposal(p, job, analysis, folder: Path, base: str, lang="es"):
    folder.mkdir(parents=True, exist_ok=True)
    pr = p["precio"]
    L = ["# Propuesta: " + job.title, f"Enlace: {job.url}",
         f"Compatibilidad: {analysis['puntaje']}/100 · Presupuesto del cliente: {job.salary or 'no indicado'}", "",
         "## Mensaje para enviar (copiar y pegar)", "", p.get("mensaje_final", ""), "",
         "## Precio", f"- Horas estimadas (incluye {round((pr.get('margen', 1) - 1) * 100)}% para imprevistos): **{pr['horas']} h**",
         f"- Tu tarifa: {pr['tarifa']:g} {pr['moneda']}/h → {pr['precio_tarifa']:g} {pr['moneda']}",
         f"- **Oferta sugerida: {pr['oferta_texto']}** · Plazo: {pr['dias']} días"]
    if pr["nota"]:
        L.append(f"- ⚠ {pr['nota']}")
    L += ["", "## Lo que entendí del proyecto", p.get("entendimiento", ""), "", "## Enfoque"]
    L += [f"{i}. {s}" for i, s in enumerate(p.get("enfoque", []), 1)]
    L += ["", "## Hitos", "| Hito | Entregable | Horas |", "|---|---|---|"]
    L += [f"| {h.get('nombre', '')} | {h.get('entregable', '')} | {h.get('horas', '')} |" for h in p.get("hitos", [])]
    for title, key in (("Experiencia relevante", "experiencia_relevante"),
                       ("Preguntas para el cliente", "preguntas_cliente"),
                       ("Supuestos y fuera de alcance", "supuestos_y_riesgos"),
                       ("⚠ Revisar antes de enviar", "advertencias")):
        if p.get(key):
            L += ["", f"## {title}"] + [f"- {x}" for x in p[key]]
    if p.get("alcance_reducido"):
        L += ["", "## Alternativa de alcance reducido", p["alcance_reducido"]]

    md = folder / f"{base}_propuesta.md"
    md.write_text("\n".join(L) + "\n", encoding="utf-8")
    msg = folder / f"{base}_mensaje.txt"
    msg.write_text(p.get("mensaje_final", ""), encoding="utf-8")
    (folder / f"{base}_propuesta.json").write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"propuesta": str(md), "mensaje": str(msg)}
