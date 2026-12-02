"""Perfil del candidato, prefiltro rápido (TF-IDF, sin costo) y calificación con LLM."""
import re
from collections import Counter

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

# Vocabulario solo para el modo demo (sin LLM)
DEMO_SKILLS = ["python", "java", "javascript", "typescript", "sql", "r", "c++", "c#", "go", "excel",
               "power bi", "tableau", "pandas", "numpy", "scikit-learn", "tensorflow", "pytorch", "keras",
               "machine learning", "deep learning", "nlp", "llm", "data analysis", "etl", "spark", "airflow",
               "docker", "kubernetes", "aws", "azure", "gcp", "git", "linux", "django", "flask", "fastapi",
               "react", "node", "postgresql", "mysql", "mongodb", "arduino", "esp32", "iot", "web scraping",
               "selenium", "beautifulsoup", "api", "rest", "estadística", "statistics", "matlab", "inglés", "english"]


def has_term(term: str, text: str) -> bool:
    return re.search(r"(?<![\w])" + re.escape(term.lower()) + r"(?![\w])", text.lower()) is not None


def trim(text, n):
    return text if len(text) <= n else text[:n] + "\n[...]"


# ---------------------------------------------------------------- perfil
PROFILE_SYSTEM = """Eres un reclutador técnico experto. Analizas hojas de vida para buscar ofertas de trabajo.
Extrae SOLO lo que dice la hoja de vida; no inventes."""

PROFILE_USER = """Hoja de vida:
<cv>
{cv}
</cv>

Devuelve este JSON:
{{
  "nombre": "...",
  "titular": "cargo/rol que mejor describe al candidato",
  "anos_experiencia": 0,
  "nivel": "estudiante|junior|semi-senior|senior",
  "habilidades": ["habilidades técnicas y herramientas concretas, máx 30"],
  "habilidades_blandas": ["..."],
  "idiomas": ["Español nativo", "Inglés B1", ...],
  "ubicacion": "ciudad, país",
  "roles_objetivo": ["roles a los que puede aplicar de forma realista"],
  "consultas_busqueda": ["6 consultas cortas EN INGLÉS para buscadores de empleo, 1-3 palabras cada una, p.ej. 'python developer', 'data analyst', 'web scraping'"]
}}"""


def extract_profile(llm, cv_text):
    def demo():
        skills = [s for s in DEMO_SKILLS if has_term(s, cv_text)]
        first = next((l.strip() for l in cv_text.splitlines() if l.strip()), "Candidato")
        return {"nombre": first, "titular": "", "anos_experiencia": 0, "nivel": "junior",
                "habilidades": skills, "habilidades_blandas": [], "idiomas": [], "ubicacion": "",
                "roles_objetivo": [], "consultas_busqueda": [s for s in skills if len(s) > 2][:6] or ["python"]}
    return llm.chat_json(PROFILE_SYSTEM, PROFILE_USER.format(cv=trim(cv_text, 15000)), fallback=demo)


# ---------------------------------------------------------------- prefiltro
def prefilter(jobs, cv_text, profile, top_n=25):
    """Ordena por similitud TF-IDF + coincidencia de habilidades. Gratis y rápido:
    así solo las mejores ofertas gastan llamadas al LLM."""
    if not jobs:
        return []
    skills = [s.lower() for s in profile.get("habilidades", []) if s]
    query_doc = cv_text + "\n" + " ".join(skills) * 2 + " " + " ".join(profile.get("roles_objetivo", []))
    docs = [j.text() for j in jobs]
    vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, max_features=30000, min_df=1)
    m = vec.fit_transform([query_doc] + docs)
    sims = cosine_similarity(m[0:1], m[1:]).ravel()

    ranked = []
    denom = max(1, min(len(skills), 12))
    for job, sim in zip(jobs, sims):
        text = job.text()
        hits = sum(1 for s in skills if has_term(s, text))
        title_hit = any(has_term(s, job.title) for s in skills)
        score = 0.6 * sim / (sims.max() or 1) + 0.3 * min(1, hits / denom) + 0.1 * title_hit
        ranked.append((job, round(float(score), 4)))
    ranked.sort(key=lambda x: x[1], reverse=True)
    return ranked[:top_n]


# ---------------------------------------------------------------- calificación LLM
SCORE_SYSTEM = """Eres un reclutador técnico honesto. Evalúas qué tan compatible es un candidato con una oferta.
Sé realista: penaliza requisitos excluyentes que no cumple (años de experiencia, idioma, título, ubicación/zona horaria si la oferta la exige).
No premies coincidencias superficiales de palabras."""

SCORE_USER = """PERFIL DEL CANDIDATO:
{profile}

HOJA DE VIDA:
<cv>
{cv}
</cv>

OFERTA ({kind}) en {source}:
Título: {title}
Empresa: {company}
Ubicación: {location}
Pago: {salary}
<oferta>
{desc}
</oferta>

Devuelve este JSON:
{{
  "puntaje": 0-100,
  "veredicto": "aplicar|aplicar con ajustes|no recomendado",
  "razones": ["2-4 razones concretas"],
  "habilidades_que_coinciden": ["..."],
  "requisitos_faltantes": ["requisitos de la oferta que el candidato NO demuestra"],
  "requisitos_excluyentes_no_cumplidos": ["..."],
  "idioma_oferta": "es|en|otro",
  "palabras_clave_ats": ["8-15 palabras clave de la oferta que un ATS buscaría"]
}}"""


def score_job(llm, profile, cv_text, job, prescore):
    def demo():
        text = job.text()
        hits = [s for s in profile.get("habilidades", []) if has_term(s, text)]
        kws = [w for w, _ in Counter(re.findall(r"[a-záéíóúñ+#]{4,}", text.lower())).most_common(12)]
        spanish = sum(text.lower().count(w) for w in (" de ", " para ", " con ", " experiencia "))
        return {"puntaje": int(min(95, 35 + prescore * 70)), "veredicto": "aplicar con ajustes",
                "razones": [f"Coinciden {len(hits)} habilidades (modo demo, sin LLM)"],
                "habilidades_que_coinciden": hits, "requisitos_faltantes": [],
                "requisitos_excluyentes_no_cumplidos": [],
                "idioma_oferta": "es" if spanish > 5 else "en", "palabras_clave_ats": kws}

    import json
    user = SCORE_USER.format(
        profile=json.dumps({k: profile.get(k) for k in
                            ("titular", "nivel", "anos_experiencia", "habilidades", "idiomas", "ubicacion")},
                           ensure_ascii=False),
        cv=trim(cv_text, 9000), kind=job.kind, source=job.source, title=job.title,
        company=job.company, location=job.location or "no indicada", salary=job.salary or "no indicado",
        desc=trim(job.description, 7000))
    res = llm.chat_json(SCORE_SYSTEM, user, fallback=demo, max_tokens=1500)
    try:
        res["puntaje"] = int(float(res.get("puntaje", 0)))
    except (TypeError, ValueError):
        res["puntaje"] = 0
    return res
