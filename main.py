#!/usr/bin/env python3
"""JobMatch: busca empleos y proyectos freelance compatibles con tu hoja de vida
y genera una versión adaptada a cada oferta usando un LLM.

Uso:
    python main.py                      # usa config.yaml
    python main.py --cv mi_cv.pdf
    python main.py --demo               # prueba todo sin API key (resultados de ejemplo)
    python main.py --solo-buscar        # busca y califica, sin adaptar CVs
"""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import yaml

from jobmatch.cv_reader import read_cv
from jobmatch.llm import LLM, LLMError
from jobmatch.matcher import extract_profile, prefilter, score_job
from jobmatch.report import write_reports
from jobmatch.sources import fetch_all, source_label
from jobmatch.storage import Storage
from jobmatch.proposal import build_proposal, save_proposal
from jobmatch.tailor import save_outputs, slug, tailor_cv


def load_env(path=".env"):
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main():
    ap = argparse.ArgumentParser(description="Busca ofertas compatibles y adapta tu hoja de vida")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--cv", help="ruta de la hoja de vida (sobrescribe config)")
    ap.add_argument("--demo", action="store_true", help="sin LLM: prueba el flujo completo gratis")
    ap.add_argument("--solo-buscar", action="store_true", help="no generar CVs ni propuestas")
    ap.add_argument("--reevaluar", action="store_true", help="ignorar historial y evaluar todo de nuevo")
    args = ap.parse_args()

    os.chdir(Path(__file__).resolve().parent)
    load_env()
    cfg = yaml.safe_load(open(args.config, encoding="utf-8"))
    bus, fil, sal, lcfg = cfg.get("busqueda", {}), cfg.get("filtro", {}), cfg.get("salida", {}), cfg.get("llm", {})
    fcfg = cfg.get("freelance", {})

    try:
        llm = LLM("demo") if args.demo else LLM(lcfg.get("provider", "anthropic"), lcfg.get("model"),
                                                 lcfg.get("base_url"), lcfg.get("temperature", 0.2))
    except LLMError as e:
        sys.exit(f"Error de configuración del LLM: {e}")

    out = Path(sal.get("carpeta", "salida")) / datetime.now().strftime("%Y-%m-%d_%H%M%S")
    out.mkdir(parents=True, exist_ok=True)

    print(f"1) Leyendo hoja de vida… (LLM: {llm.provider}/{llm.model})")
    cv_text = read_cv(args.cv or cfg["cv"])
    profile = extract_profile(llm, cv_text)
    (out / "perfil.json").write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"   {profile.get('nombre', '')} · {profile.get('titular', '')} · "
          f"{len(profile.get('habilidades', []))} habilidades")

    queries = bus.get("consultas") or profile.get("consultas_busqueda", [])
    queries = queries[: bus.get("max_consultas", 4)]
    print(f"2) Buscando ofertas: {queries}")
    jobs = fetch_all(queries, bus)
    print(f"   {len(jobs)} ofertas únicas tras filtros")

    db = Storage(sal.get("historial", "historial.db"))
    if not args.reevaluar:
        new = [j for j in jobs if not db.seen(j.uid)]
        if len(new) < len(jobs):
            print(f"   {len(jobs) - len(new)} ya evaluadas antes (se omiten; usa --reevaluar)")
        jobs = new

    top = prefilter(jobs, cv_text, profile, fil.get("top_prefiltro", 25))
    print(f"3) Evaluando con LLM las {len(top)} más prometedoras…")
    results = []
    for i, (job, pre) in enumerate(top, 1):
        try:
            a = score_job(llm, profile, cv_text, job, pre)
        except Exception as e:
            print(f"   ! error evaluando '{job.title}': {e}")
            continue
        results.append((job, a))
        db.save(job, a)
        print(f"   [{i:>2}/{len(top)}] {a['puntaje']:>3}  {job.title[:55]} — {job.company[:25]} ({source_label(job.source)})")

    min_score = fil.get("puntaje_minimo", 65)
    chosen = sorted([r for r in results if r[1]["puntaje"] >= min_score],
                    key=lambda r: r[1]["puntaje"], reverse=True)[: fil.get("max_adaptaciones", 10)]

    files_by_uid = {}
    if not args.solo_buscar and chosen:
        print(f"4) Preparando CVs y propuestas para {len(chosen)} ofertas (puntaje ≥ {min_score})…")
        for job, a in chosen:
            lang = sal.get("idioma_cv", "auto")
            if lang == "auto":
                lang = "en" if (a.get("idioma_oferta") or job.language) == "en" else "es"
            files = {}
            is_free = job.kind == "freelance"
            if not is_free or fcfg.get("adaptar_cv", False):
                try:
                    latex_cfg = sal.get("latex") or {}
                    cv = tailor_cv(llm, cv_text, job, a, lang,
                                   sal.get("carta_presentacion", True) and not is_free,
                                   one_page=bool(latex_cfg.get("activar") and latex_cfg.get("una_pagina", True)))
                    files.update(save_outputs(cv, job, a, out / "cvs_adaptados", lang, latex_cfg))
                    warn = f"  ⚠ {len(cv['advertencias'])} cosas por revisar" if cv.get("advertencias") else ""
                    extra = " + .tex" if files.get("tex") else ""
                    extra += " + .pdf" if files.get("pdf") else ""
                    print(f"   ✓ CV: {Path(files['docx']).name}{extra}{warn}")
                except Exception as e:
                    print(f"   ! error adaptando '{job.title}': {e}")
            if is_free and fcfg.get("generar_propuesta", True):
                try:
                    plang = job.language if job.language in ("es", "en", "pt") else lang
                    prop = build_proposal(llm, cv_text, job, a, fcfg, plang)
                    base = f"{a['puntaje']:02d}_{slug(job.title, 50)}"
                    files.update(save_proposal(prop, job, a, out / "propuestas_freelance", base, plang))
                    pr = prop["precio"]
                    warn = f"  ⚠ {len(prop['advertencias'])} por revisar" if prop.get("advertencias") else ""
                    print(f"   ✓ Propuesta: {job.title[:45]} → {pr['oferta_texto']}, {pr['dias']} días{warn}")
                except Exception as e:
                    print(f"   ! error en propuesta '{job.title}': {e}")
            files_by_uid[job.uid] = files
            db.save(job, a, files)
    elif not chosen:
        print(f"4) Ninguna oferta superó {min_score} puntos. Baja 'puntaje_minimo' o cambia las consultas.")

    rows = []
    for job, a in results:
        rows.append({"puntaje": a["puntaje"], "veredicto": a.get("veredicto", ""), "tipo": job.kind, "idioma": job.language,
                     "titulo": job.title, "empresa": job.company, "ubicacion": job.location,
                     "pago": job.salary, "fuente": source_label(job.source), "url": job.url,
                     "coinciden": ", ".join(a.get("habilidades_que_coinciden", [])[:8]),
                     "faltan": ", ".join(a.get("requisitos_faltantes", [])[:6]),
                     "cv_adaptado": files_by_uid.get(job.uid, {}).get("docx", ""),
                     "propuesta": files_by_uid.get(job.uid, {}).get("propuesta", "")})
    for r in rows:  # enlaces relativos desde el reporte
        for key in ("cv_adaptado", "propuesta"):
            if r[key]:
                r[key] = str(Path(r[key]).relative_to(out))
    report = write_reports(rows, out, profile)
    print(f"\nListo. Reporte: {report.resolve()}  (llamadas al LLM: {llm.calls})")


if __name__ == "__main__":
    main()
