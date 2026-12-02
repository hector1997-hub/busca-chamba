"""Reporte de resultados en CSV y HTML (se abre en el navegador)."""
import csv
import html
from pathlib import Path


def write_reports(rows, folder: Path, profile):
    folder.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda r: r["puntaje"], reverse=True)

    cols = ["puntaje", "veredicto", "tipo", "idioma", "titulo", "empresa", "ubicacion", "pago", "fuente", "url",
            "coinciden", "faltan", "cv_adaptado", "propuesta"]
    with open(folder / "resultados.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    def color(p):
        return "#1a7f37" if p >= 75 else "#9a6700" if p >= 55 else "#888"

    trs = []
    for r in rows:
        e = {k: html.escape(str(r.get(k, ""))) for k in cols}
        links = []
        if r.get("cv_adaptado"):
            links.append(f'<a href="{html.escape(r["cv_adaptado"])}">CV adaptado</a>')
        if r.get("propuesta"):
            links.append(f'<a href="{html.escape(r["propuesta"])}">Propuesta</a>')
        cv_link = "<br>".join(links)
        trs.append(f"""<tr>
<td style="color:{color(r['puntaje'])};font-weight:700;font-size:1.2em">{e['puntaje']}</td>
<td><a href="{e['url']}" target="_blank"><b>{e['titulo']}</b></a><br><small>{e['empresa']} · {e['ubicacion']}</small></td>
<td>{e['tipo']} · {e['idioma']}<br><small>{e['fuente']}</small></td><td><small>{e['pago']}</small></td>
<td>{e['veredicto']}</td><td><small>✔ {e['coinciden']}<br>✘ {e['faltan']}</small></td><td>{cv_link}</td></tr>""")

    page = f"""<!doctype html><html lang="es"><meta charset="utf-8"><title>Ofertas compatibles</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem;color:#222}}table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #ddd;padding:.5rem;vertical-align:top;text-align:left}}th{{background:#f4f4f4}}
a{{color:#0b57d0}}small{{color:#555}}</style>
<h1>Ofertas compatibles</h1><p>{html.escape(profile.get('nombre', ''))} — {html.escape(profile.get('titular', ''))}
· {len(rows)} ofertas evaluadas</p>
<table><tr><th>Puntaje</th><th>Oferta</th><th>Tipo</th><th>Pago</th><th>Veredicto</th><th>Habilidades</th><th>Archivos</th></tr>
{''.join(trs)}</table></html>"""
    (folder / "reporte.html").write_text(page, encoding="utf-8")
    return folder / "reporte.html"
