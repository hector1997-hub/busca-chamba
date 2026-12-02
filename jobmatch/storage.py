"""Historial en SQLite: evita volver a evaluar (y pagar) ofertas ya vistas en corridas anteriores."""
import json
import sqlite3
from datetime import datetime


class Storage:
    def __init__(self, path="historial.db"):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS ofertas (
            uid TEXT PRIMARY KEY, fuente TEXT, titulo TEXT, empresa TEXT, url TEXT, tipo TEXT,
            puntaje INTEGER, veredicto TEXT, analisis TEXT, archivos TEXT, fecha TEXT)""")
        self.db.commit()

    def seen(self, uid):
        return self.db.execute("SELECT 1 FROM ofertas WHERE uid=?", (uid,)).fetchone() is not None

    def save(self, job, analysis, files=None):
        self.db.execute("INSERT OR REPLACE INTO ofertas VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            job.uid, job.source, job.title, job.company, job.url, job.kind,
            analysis.get("puntaje", 0), analysis.get("veredicto", ""),
            json.dumps(analysis, ensure_ascii=False), json.dumps(files or {}),
            datetime.now().isoformat(timespec="seconds")))
        self.db.commit()
