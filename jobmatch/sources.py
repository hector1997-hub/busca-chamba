"""Fuentes de ofertas con API pública (sin scraping de sitios que lo prohíben).

Empleo remoto: Remotive, RemoteOK, Arbeitnow, Jobicy
Freelance:     Freelancer.com (API pública de proyectos activos)
Empresas:      'empresas' -> portales de empleo de empresas concretas (lista en empresas.yaml),
               vía la API pública de su plataforma: Greenhouse, Lever, Ashby, SmartRecruiters, Workable
Local:         'archivo' -> un JSON propio con ofertas que pegues tú (LinkedIn, Computrabajo...)

Para agregar una fuente nueva: escribe una función `def fuente(query, cfg) -> list[Job]`
y regístrala en SOURCES.
"""
import html
import json
import re
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

import requests
import yaml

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


# ---------------------------------------------------------------- portales de empresas (ATS)
# Muchas empresas publican sus vacantes en una plataforma de reclutamiento (ATS) que ofrece una
# API pública de solo lectura, hecha para mostrar esas vacantes en otros sitios. Un conector por
# plataforma sirve para todas las empresas que la usan. La lista de empresas va en empresas.yaml.

# Ubicaciones aceptadas por defecto (sin tildes ni mayúsculas). Las grandes empresas publican
# vacantes de todo el mundo; esto deja solo Colombia y las abiertas a LATAM.
UBICACIONES_DEFECTO = ["colombia", "bogota", "medellin", "cali", "barranquilla", "bucaramanga",
                       "cartagena", "pereira", "manizales", "latam", "latin america", "latinoamerica",
                       "south america", "americas"]
MAX_DETALLES = 60   # SmartRecruiters exige una petición por vacante para traer la descripción


def _norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return s.lower()


def _location_filter(keywords):
    """Devuelve una función que dice si una ubicación contiene alguna de las palabras.
    Usa límites de palabra para que 'cali' no coincida con 'California'. Lista vacía = todas."""
    pats = [re.compile(r"\b" + re.escape(_norm(k)) + r"\b") for k in keywords]
    return lambda loc: not pats or any(p.search(_norm(loc)) for p in pats)


def _ms_to_iso(ms) -> str:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return ""


def _greenhouse(emp, keep):
    data = _get(f"https://boards-api.greenhouse.io/v1/boards/{emp['id']}/jobs", {"content": "true"})
    return [Job("greenhouse", f"{emp['id']}-{j['id']}", j.get("title", ""), emp["nombre"],
                j.get("absolute_url", ""), clean_html(html.unescape(j.get("content") or "")),
                (j.get("location") or {}).get("name", ""),
                [d.get("name", "") for d in j.get("departments") or [] if d.get("name")],
                "empleo", "", j.get("first_published") or j.get("updated_at", ""))
            for j in data.get("jobs", [])]


def _lever(emp, keep):
    data = _get(f"https://api.lever.co/v0/postings/{emp['id']}", {"mode": "json"})
    out = []
    for j in data:
        cat = j.get("categories") or {}
        loc = ", ".join(x for x in (cat.get("allLocations") or [cat.get("location")]) if x)
        if j.get("workplaceType") == "remote":
            loc = "Remoto · " + loc
        parts = [j.get("descriptionPlain") or clean_html(j.get("description", ""))]
        for block in j.get("lists") or []:
            parts.append(block.get("text", "") + "\n" + clean_html(block.get("content", "")))
        parts.append(j.get("additionalPlain", ""))
        sr = j.get("salaryRange") or {}
        sal = f"{sr.get('currency', '')} {sr['min']}-{sr.get('max', '')} {sr.get('interval', '')}".strip() \
            if sr.get("min") else ""
        out.append(Job("lever", f"{emp['id']}-{j['id']}", j.get("text", ""), emp["nombre"],
                       j.get("hostedUrl", ""), "\n".join(p for p in parts if p), loc,
                       [x for x in (cat.get("team"), cat.get("department"), cat.get("commitment")) if x],
                       "empleo", sal, _ms_to_iso(j.get("createdAt"))))
    return out


def _ashby(emp, keep):
    data = _get(f"https://api.ashbyhq.com/posting-api/job-board/{emp['id']}", {"includeCompensation": "true"})
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location")] + [s.get("location") for s in j.get("secondaryLocations") or []]
        loc = ", ".join(x for x in locs if x)
        if j.get("isRemote"):
            loc = "Remoto · " + loc
        comp = (j.get("compensation") or {}).get("compensationTierSummary") or ""
        out.append(Job("ashby", f"{emp['id']}-{j['id']}", j.get("title", ""), emp["nombre"],
                       j.get("jobUrl", ""), j.get("descriptionPlain") or clean_html(j.get("descriptionHtml", "")),
                       loc, [x for x in (j.get("department"), j.get("team"), j.get("employmentType")) if x],
                       "empleo", comp, j.get("publishedAt", "")))
    return out


def _smartrecruiters(emp, keep):
    base = f"https://api.smartrecruiters.com/v1/companies/{emp['id']}/postings"
    params = {"limit": 100}
    if emp.get("pais", "co"):            # la API filtra por país (código ISO); pais: null = todos
        params["country"] = emp.get("pais", "co")
    out = []
    for p in _get(base, params).get("content", []):
        loc = p.get("location") or {}
        loc_txt = loc.get("fullLocation") or ", ".join(x for x in (loc.get("city"), loc.get("country")) if x)
        if loc.get("remote"):
            loc_txt = "Remoto · " + loc_txt
        if not keep(loc_txt):
            continue                      # filtrar antes de pedir el detalle ahorra peticiones
        if len(out) >= MAX_DETALLES:
            break
        d = _get(f"{base}/{p['id']}")
        secs = (d.get("jobAd") or {}).get("sections") or {}
        desc = "\n".join(clean_html((secs.get(k) or {}).get("text", ""))
                         for k in ("jobDescription", "qualifications", "additionalInformation"))
        out.append(Job("smartrecruiters", f"{emp['id']}-{p['id']}", p.get("name", ""), emp["nombre"],
                       d.get("postingUrl") or f"https://jobs.smartrecruiters.com/{emp['id']}/{p['id']}",
                       desc, loc_txt,
                       [x for x in ((p.get("function") or {}).get("label"),
                                    (p.get("experienceLevel") or {}).get("label")) if x],
                       "empleo", "", p.get("releasedDate", "")))
        time.sleep(0.2)
    return out


def _workable(emp, keep):
    data = _get(f"https://apply.workable.com/api/v1/widget/accounts/{emp['id']}", {"details": "true"})
    out = []
    for j in data.get("jobs", []):
        loc = ", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x)
        if j.get("telecommuting"):
            loc = "Remoto · " + loc
        out.append(Job("workable", f"{emp['id']}-{j.get('shortcode')}", j.get("title", ""), emp["nombre"],
                       j.get("url") or j.get("shortlink", ""), clean_html(j.get("description", "")), loc,
                       [x for x in (j.get("department"), j.get("employment_type")) if x],
                       "empleo", "", j.get("published_on") or j.get("created_at", "")))
    return out


PLATAFORMAS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby,
               "smartrecruiters": _smartrecruiters, "workable": _workable}


def _load_companies(path):
    if not path:
        return []
    data = yaml.safe_load(open(path, encoding="utf-8")) or {}
    return (data.get("empresas") if isinstance(data, dict) else data) or []


def _merge_duplicates(jobs):
    """Algunas empresas publican la misma vacante una vez por ciudad. Se deja una sola
    (la primera) con todas las ubicaciones, para no pagar varias calificaciones del LLM."""
    merged = {}
    for j in jobs:
        key = (j.company, _norm(j.title).strip())
        if key not in merged:
            merged[key] = j
            continue
        first = merged[key]
        extra = j.location.replace("Remoto · ", "")
        if extra and extra not in first.location and len(first.location) < 200:
            first.location += " | " + extra
    return list(merged.values())


def empresas(query, cfg):
    """Vacantes de los portales de las empresas listadas en `archivo_empresas`.
    Se descargan una vez por corrida y luego se filtran por cada consulta."""
    def load():
        default_kw = cfg.get("ubicaciones_empresas", UBICACIONES_DEFECTO)
        out = []
        for emp in _load_companies(cfg.get("archivo_empresas")):
            fn = PLATAFORMAS.get(str(emp.get("plataforma", "")).lower())
            if not fn or not emp.get("id"):
                print(f"  ! empresa mal configurada (plataforma o id): {emp}")
                continue
            emp = {**emp, "nombre": emp.get("nombre") or emp["id"]}
            keep = _location_filter(emp.get("ubicaciones", default_kw))
            try:
                jobs = [j for j in fn(emp, keep) if keep(j.location)]
            except Exception as e:  # una empresa caída no detiene el resto
                print(f"  ! {emp['nombre']} ({emp['plataforma']}): {type(e).__name__}: {str(e)[:100]}")
                continue
            out.extend(jobs)
            time.sleep(0.3)
        return _merge_duplicates(out)
    return [j for j in _cached("empresas", load) if _matches(j, query)]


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
           "jobicy": jobicy, "freelancer": freelancer, "empresas": empresas, "archivo": archivo}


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
                # 'empresas' junta muchos portales en una sola fuente: tiene su propio tope
                limit = cfg.get("max_empresas_por_consulta", 150) if name == "empresas" \
                    else cfg.get("max_por_fuente", 40)
                for job in fn(q, cfg)[:limit]:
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
