"""Fuentes de ofertas con API pública (sin scraping de sitios que lo prohíben).

Empleo remoto: Remotive, RemoteOK, Arbeitnow, Jobicy
Freelance:     Freelancer.com (API pública de proyectos activos)
Local:         'archivo' -> un JSON propio con ofertas que pegues tú (LinkedIn, Computrabajo...)

Para agregar una fuente nueva: escribe una función `def fuente(query, cfg) -> list[Job]`
y regístrala en SOURCES.
"""
import html
import json
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

import requests

UA = {"User-Agent": "Mozilla/5.0 (compatible; JobMatch/1.0; uso personal)"}
TIMEOUT = 30


@dataclass
class Job:
    source: str
    source_id: str
    title: str
    company: str
    url: str
    description: str
    location: str = ""
    tags: list = field(default_factory=list)
    kind: str = "empleo"          # empleo | freelance
    salary: str = ""
    date: str = ""
    language: str = ""            # se llena en fetch_all: es | en | pt | de | fr | ?
    budget: dict = field(default_factory=dict)   # freelance: {"min", "max", "currency"}
    hourly: bool = False                         # freelance: pago por hora

    @property
    def uid(self):
        return f"{self.source}:{self.source_id}"

    def text(self):
        return f"{self.title}\n{self.company}\n{' '.join(self.tags)}\n{self.description}"

    def to_dict(self):
        d = asdict(self)
        d["uid"] = self.uid
        return d


# ---------------------------------------------------------------- utilidades
def clean_html(s: str) -> str:
    if not s:
        return ""
    s = re.sub(r"(?i)<\s*(br|/p|/li|/div|/h\d|li)[^>]*>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\xa0]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()


def parse_date(v):
    if v in (None, ""):
        return None
    try:
        if isinstance(v, (int, float)) or str(v).isdigit():
            return datetime.fromtimestamp(int(v), tz=timezone.utc)
        s = str(v).replace("Z", "+00:00").replace(" ", "T", 1)
        d = datetime.fromisoformat(s[:25]) if "T" in s else datetime.fromisoformat(s[:10])
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


# Palabras frecuentes y propias de cada idioma. Se evitan las que comparten varios idiomas
# ("de", "la", "en", "que"...), porque hacían que el francés se detectara como español.
STOPWORDS = {
    "es": "el los las del y para con una por como más pero sus también años nuestro nuestra buscamos "
          "experiencia empresa trabajo conocimientos requisitos desarrollo equipo ofrecemos puesto cuenta hasta".split(),
    "en": "the and to of in for is you with on are we our will be your as this that have "
          "experience team work skills looking".split(),
    "pt": "não uma os do da para com por mais das dos você vaga empresa experiência trabalho "
          "conhecimento também nossa são".split(),
    "de": "und der die das mit für ist ein eine wir sie zu den von auf bei uns ihre erfahrung kenntnisse".split(),
    "fr": "le les des et est une pour dans vous nous avec sur sont votre expérience équipe travail "
          "poste du au aux qui ce pas être".split(),
    "it": "il di che e per sono gli della delle nella non anche esperienza lavoro siamo".split(),
    "nl": "het een en van is op te met voor zijn wij je jouw ervaring werk bij".split(),
    "id": "yang dan untuk dengan ini dari ke akan saya kami bisa tidak ada aplikasi pengguna "
          "juga harus atau dapat".split(),
}
_STOPSETS = {lang: set(words) for lang, words in STOPWORDS.items()}
# Letras que casi solo aparecen en un idioma: suman puntos extra
_LETTERS = {"es": "ñ¿¡", "fr": "çèêàâû", "pt": "ãõ", "de": "ßäöü"}


def detect_language(text: str) -> str:
    """Detección rápida y sin dependencias: cuenta palabras propias de cada idioma.
    Devuelve "?" si el texto es muy corto o si ningún idioma gana con claridad."""
    low = text.lower()
    words = re.findall(r"[a-záéíóúñãõçàèâêôûüöäß]+", low)[:600]
    if len(words) < 8:
        return "?"
    scores = {lang: sum(1 for w in words if w in sw) for lang, sw in _STOPSETS.items()}
    for lang, letters in _LETTERS.items():
        scores[lang] += min(5, sum(low.count(c) for c in letters))
    ranked = sorted(scores, key=scores.get, reverse=True)
    best, second = ranked[0], ranked[1]
    if scores[best] < 3 or scores[best] < 1.3 * scores[second]:
        return "?"
    return best


def _get(url, params=None):
    r = requests.get(url, params=params, headers=UA, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def _matches(job: Job, query: str) -> bool:
    """Filtro local para APIs que no tienen búsqueda: al menos un término en título/tags,
    o la frase completa en la descripción."""
    q = query.lower()
    terms = [t for t in re.findall(r"[\w+#.]+", q) if len(t) > 2]
    head = (job.title + " " + " ".join(job.tags)).lower()
    return any(t in head for t in terms) or q in job.description.lower()


_cache = {}


def _cached(name, loader):
    if name not in _cache:
        _cache[name] = loader()
    return _cache[name]


# ---------------------------------------------------------------- fuentes
def remotive(query, cfg):
    data = _get("https://remotive.com/api/remote-jobs",
                {"search": query, "limit": cfg.get("max_por_fuente", 40)})
    return [Job("remotive", str(j["id"]), j["title"], j.get("company_name", ""), j["url"],
                clean_html(j.get("description", "")), j.get("candidate_required_location", ""),
                j.get("tags", []) or [], "empleo", j.get("salary", "") or "", j.get("publication_date", ""))
            for j in data.get("jobs", [])]


def remoteok(query, cfg):
    def load():
        data = _get("https://remoteok.com/api")
        out = []
        for j in data:
            if not isinstance(j, dict) or "id" not in j or "position" not in j:
                continue  # el primer elemento es el aviso legal
            sal = ""
            if j.get("salary_min"):
                sal = f"USD {j['salary_min']}-{j.get('salary_max', '')}"
            out.append(Job("remoteok", str(j["id"]), j["position"], j.get("company", ""),
                           j.get("url") or f"https://remoteok.com/remote-jobs/{j['id']}",
                           clean_html(j.get("description", "")), j.get("location", ""),
                           j.get("tags", []) or [], "empleo", sal, j.get("date", "")))
        return out
    return [j for j in _cached("remoteok", load) if _matches(j, query)]


def arbeitnow(query, cfg):
    def load():
        out = []
        for page in (1, 2, 3):
            data = _get("https://www.arbeitnow.com/api/job-board-api", {"page": page})
            for j in data.get("data", []):
                out.append(Job("arbeitnow", j["slug"], j["title"], j.get("company_name", ""), j["url"],
                               clean_html(j.get("description", "")),
                               ("Remoto · " if j.get("remote") else "") + (j.get("location") or ""),
                               j.get("tags", []) or [], "empleo", "", str(j.get("created_at", ""))))
            time.sleep(0.5)
        return out
    return [j for j in _cached("arbeitnow", load) if _matches(j, query)]


def jobicy(query, cfg):
    tag = re.sub(r"\s+", "-", query.strip().lower())
    data = _get("https://jobicy.com/api/v2/remote-jobs",
                {"count": min(cfg.get("max_por_fuente", 40), 50), "tag": tag})
    out = []
    for j in data.get("jobs", []) or []:
        sal = ""
        if j.get("annualSalaryMin"):
            sal = f"{j.get('salaryCurrency', '')} {j['annualSalaryMin']}-{j.get('annualSalaryMax', '')}"
        ind = j.get("jobIndustry") or []
        out.append(Job("jobicy", str(j["id"]), clean_html(j.get("jobTitle", "")), j.get("companyName", ""),
                       j["url"], clean_html(j.get("jobDescription") or j.get("jobExcerpt", "")),
                       j.get("jobGeo", ""), ind if isinstance(ind, list) else [ind],
                       "empleo", sal, j.get("pubDate", "")))
    return out


def freelancer(query, cfg):
    data = _get("https://www.freelancer.com/api/projects/0.1/projects/active/",
                {"query": query, "limit": min(cfg.get("max_por_fuente", 40), 50),
                 "full_description": "true", "job_details": "true"})
    out = []
    for p in data.get("result", {}).get("projects", []):
        b = p.get("budget") or {}
        cur = (p.get("currency") or {}).get("code", "")
        tipo = "por hora" if p.get("type") == "hourly" else "precio fijo"
        sal = f"{b.get('minimum', '?')}-{b.get('maximum', '?')} {cur} ({tipo})"
        out.append(Job("freelancer", str(p["id"]), p.get("title", ""), "Cliente Freelancer.com",
                       f"https://www.freelancer.com/projects/{p.get('seo_url', p['id'])}",
                       clean_html(p.get("description") or p.get("preview_description", "")), "Remoto",
                       [x.get("name", "") for x in p.get("jobs", []) or []], "freelance", sal,
                       str(p.get("time_submitted", "")),
                       budget={"min": b.get("minimum"), "max": b.get("maximum"), "currency": cur},
                       hourly=p.get("type") == "hourly"))
    return out


def archivo(query, cfg):
    """Ofertas propias en JSON: [{"title","company","url","description","location","kind",...}]"""
    def load():
        path = cfg.get("archivo_ofertas")
        if not path:
            return []
        items = json.loads(open(path, encoding="utf-8").read())
        return [Job("archivo", str(it.get("id", i)), it["title"], it.get("company", ""),
                    it.get("url", ""), it.get("description", ""), it.get("location", ""),
                    it.get("tags", []), it.get("kind", "empleo"), it.get("salary", ""), it.get("date", ""),
                    budget=it.get("budget", {}), hourly=it.get("hourly", False))
                for i, it in enumerate(items)]
    return _cached("archivo", load)  # se evalúan todas, sin filtrar por consulta


SOURCES = {"remotive": remotive, "remoteok": remoteok, "arbeitnow": arbeitnow,
           "jobicy": jobicy, "freelancer": freelancer, "archivo": archivo}


# ---------------------------------------------------------------- orquestación
def fetch_all(queries, cfg, log=print):
    names = cfg.get("fuentes", list(SOURCES))
    max_days = cfg.get("dias_maximos")
    excluded = [w.lower() for w in cfg.get("palabras_excluidas", [])]
    languages = [l.lower() for l in (cfg.get("idiomas") or [])]
    limit_date = datetime.now(timezone.utc) - timedelta(days=max_days) if max_days else None

    found = {}
    for name in names:
        fn = SOURCES.get(name)
        if not fn:
            log(f"  ! fuente desconocida: {name}")
            continue
        n_before = len(found)
        for q in (queries if name != "archivo" else [""]):
            try:
                for job in fn(q, cfg)[: cfg.get("max_por_fuente", 40)]:
                    found.setdefault(job.uid, job)
            except Exception as e:  # una fuente caída no detiene el resto
                log(f"  ! {name} ('{q}'): {type(e).__name__}: {str(e)[:120]}")
                break
            time.sleep(0.7)  # ser amable con las APIs
        log(f"  · {name}: {len(found) - n_before} ofertas")

    jobs, skipped_lang = [], {}
    for job in found.values():
        d = parse_date(job.date)
        if limit_date and d and d < limit_date:
            continue
        blob = (job.title + " " + job.description).lower()
        if any(w in blob for w in excluded):
            continue
        if len(job.description) < 40:
            continue
        job.language = detect_language(job.title + " " + job.description)
        if languages and job.language not in languages:
            # Las de idioma dudoso ("?") se descartan, salvo que se pida dejarlas pasar
            if job.language != "?" or cfg.get("descartar_idioma_desconocido", True):
                skipped_lang[job.language] = skipped_lang.get(job.language, 0) + 1
                continue
        jobs.append(job)
    if skipped_lang:
        log("  · descartadas por idioma: " + ", ".join(f"{k}={v}" for k, v in skipped_lang.items()))
    return jobs
