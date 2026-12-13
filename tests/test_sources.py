"""Pruebas de las fuentes Get on Board, Himalayas y We Work Remotely, sin red.

Usan respuestas reales guardadas en tests/fixtures/ (recortadas). Para correrlas:
    python -m unittest discover -s tests -v
"""
import copy
import json
import unittest
from pathlib import Path
from unittest import mock

import requests

from jobmatch import sources as S

FIX = Path(__file__).parent / "fixtures"
FUTURO, PASADO = 4102444800, 946684800      # 2100-01-01 y 2000-01-01


def fixture(name):
    return (FIX / name).read_text(encoding="utf-8")


class FakeResponse:
    def __init__(self, body="", status=200, headers=None):
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.status_code = status
        self.headers = headers or {}

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Error")


class SourceTest(unittest.TestCase):
    """Base: sin red, sin esperas reales y sin caché entre pruebas."""

    def setUp(self):
        S._cache.clear()
        self.sleep = self._patch(S.time, "sleep")
        self.get = self._patch(S.requests, "get")
        self.get.side_effect = AssertionError("petición inesperada")

    def _patch(self, obj, attr):
        p = mock.patch.object(obj, attr)
        self.addCleanup(p.stop)
        return p.start()

    def respond(self, *responses):
        self.get.side_effect = list(responses)

    def call(self, i=0):
        args, kwargs = self.get.call_args_list[i]
        return args[0], kwargs.get("params") or {}


# ---------------------------------------------------------------- Get on Board
class GetOnBoardTest(SourceTest):
    def setUp(self):
        super().setUp()
        self.data = json.loads(fixture("getonbrd_search.json"))

    def test_normaliza_al_modelo_job(self):
        self.respond(FakeResponse(self.data))
        jobs = S.getonbrd("react", {})
        self.assertEqual(len(jobs), 2)
        j, raw = jobs[0], self.data["data"][0]
        self.assertEqual(j.source, "getonbrd")
        self.assertEqual(j.uid, f"getonbrd:{raw['id']}")
        self.assertEqual(j.title, "React Front-end Developer")
        self.assertEqual(j.company, "ParrotBot")                     # viene de expand=["company"]
        self.assertEqual(j.url, raw["links"]["public_url"])          # enlace a la oferta pública
        self.assertEqual(j.salary, "USD 1500-1800/mes")
        self.assertEqual(j.location, "Remoto · Remote")
        self.assertEqual(j.tags, ["Programming"])
        self.assertIn("integral part of the small clients team", j.description)   # sección functions
        self.assertNotIn("<p>", j.description)
        self.assertIsNotNone(S.parse_date(j.date))

    def test_muestra_get_on_board_como_fuente(self):
        self.assertEqual(S.source_label("getonbrd"), "Get on Board")

    def test_usa_la_url_configurada_y_los_parametros(self):
        self.respond(FakeResponse(self.data))
        S.getonbrd("react", {"getonbrd_api": "https://sandbox.getonbrd.dev/api/v0/"})
        url, params = self.call()
        self.assertEqual(url, "https://sandbox.getonbrd.dev/api/v0/search/jobs")
        self.assertEqual(params["query"], "react")
        self.assertEqual(params["expand"], '["company"]')
        self.assertEqual(params["page"], 1)

    def test_produccion_por_defecto(self):
        self.respond(FakeResponse(self.data))
        S.getonbrd("react", {})
        self.assertEqual(self.call()[0], "https://www.getonbrd.com/api/v0/search/jobs")

    def test_pagina_hasta_total_pages_con_pausa(self):
        p1 = copy.deepcopy(self.data); p1["meta"]["total_pages"] = 2
        p2 = copy.deepcopy(self.data); p2["meta"].update(page=2, total_pages=2)
        self.respond(FakeResponse(p1), FakeResponse(p2))
        jobs = S.getonbrd("react", {"max_por_fuente": 100})
        self.assertEqual(self.get.call_count, 2)                      # no pide una tercera página
        self.assertEqual(self.call(1)[1]["page"], 2)
        self.sleep.assert_called_with(S.PAUSA_PAGINAS)
        self.assertEqual(len(jobs), 4)

    def test_respeta_retry_after_en_429(self):
        self.respond(FakeResponse("", 429, {"Retry-After": "7"}), FakeResponse(self.data))
        jobs = S.getonbrd("react", {})
        self.assertEqual(len(jobs), 2)
        self.sleep.assert_any_call(7)

    def test_abandona_si_la_espera_es_excesiva(self):
        self.respond(FakeResponse("", 429, {"Retry-After": "3600"}))
        with self.assertRaises(requests.HTTPError):
            S.getonbrd("react", {})
        self.assertNotIn(mock.call(3600), self.sleep.call_args_list)


# ---------------------------------------------------------------- Himalayas
class HimalayasTest(SourceTest):
    def setUp(self):
        super().setUp()
        self.data = json.loads(fixture("himalayas_search.json"))
        for j in self.data["jobs"]:
            j["expiryDate"] = FUTURO
        self.empty = {"jobs": [], "totalCount": 0}

    def test_busca_por_consulta_y_pais_colombia(self):
        self.respond(FakeResponse(self.data), FakeResponse(self.empty))
        S.himalayas("react", {})
        url, params = self.call()
        self.assertEqual(url, "https://himalayas.app/jobs/api/search")
        self.assertEqual(params["q"], "react")
        self.assertEqual(params["country"], "Colombia")

    def test_normaliza_al_modelo_job(self):
        self.respond(FakeResponse(self.data), FakeResponse(self.empty))
        jobs = S.himalayas("react", {})
        self.assertEqual(len(jobs), 3)
        j, raw = jobs[0], self.data["jobs"][0]
        self.assertEqual(j.source, "himalayas")
        self.assertEqual(j.title, raw["title"])
        self.assertEqual(j.company, raw["companyName"])
        self.assertEqual(j.url, raw["applicationLink"])          # sin cambios, apunta a himalayas.app
        self.assertTrue(j.url.startswith("https://himalayas.app/"))
        self.assertIn("Colombia", j.location)
        self.assertIn("Senior", j.tags)
        self.assertNotIn("<p>", j.description)
        self.assertEqual(S.source_label("himalayas"), "Himalayas")

    def test_ubicacion_sin_restricciones_es_cualquier_pais(self):
        self.respond(FakeResponse(self.data), FakeResponse(self.empty))
        jobs = S.himalayas("react", {})
        self.assertEqual(jobs[2].location, "Remoto · Cualquier país")   # locationRestrictions vacío

    def test_descarta_ofertas_vencidas(self):
        self.data["jobs"][1]["expiryDate"] = PASADO
        self.respond(FakeResponse(self.data), FakeResponse(self.empty))
        titles = [j.title for j in S.himalayas("react", {})]
        self.assertNotIn(self.data["jobs"][1]["title"], titles)
        self.assertEqual(len(titles), 2)

    def test_pagina_hasta_una_vacia_y_quita_duplicadas(self):
        self.respond(FakeResponse(self.data), FakeResponse(self.data), FakeResponse(self.empty))
        jobs = S.himalayas("react", {"max_por_fuente": 100})
        self.assertEqual(self.get.call_count, 3)
        self.assertEqual([self.call(i)[1]["page"] for i in range(3)], [1, 2, 3])
        self.assertEqual(len(jobs), 3)                          # la página 2 repetía las mismas

    def test_no_pide_mas_paginas_de_las_necesarias(self):
        self.respond(FakeResponse(self.data), FakeResponse(self.data))
        S.himalayas("react", {"max_por_fuente": 40})            # 40 / 20 por página = 2 páginas
        self.assertEqual(self.get.call_count, 2)

    def test_pais_configurable(self):
        self.respond(FakeResponse(self.empty))
        S.himalayas("react", {"himalayas_pais": "Mexico"})
        self.assertEqual(self.call()[1]["country"], "Mexico")


# ---------------------------------------------------------------- We Work Remotely
class WeWorkRemotelyTest(SourceTest):
    def feeds(self):
        self.respond(FakeResponse(fixture("wwr_backend.rss")), FakeResponse(fixture("wwr_fullstack.rss")))

    def test_lee_los_dos_feeds(self):
        self.feeds()
        jobs = S.wwr("engineer", {})
        urls = [self.call(i)[0] for i in range(self.get.call_count)]
        self.assertEqual(urls, list(S.WWR_FEEDS.values()))
        self.assertIn("back-end-programming", urls[0])
        self.assertIn("full-stack-programming", urls[1])
        self.assertEqual(len(S._cache["wwr"]), 4)               # 2 ofertas por feed
        self.assertEqual(len(jobs), 3)                          # "Senior GRC Analyst" no es "engineer"

    def test_normaliza_al_modelo_job_con_enlace_original(self):
        self.feeds()
        j = S.wwr("engineer", {})[0]
        self.assertEqual(j.source, "wwr")
        self.assertEqual(j.company, "Sezzle")                   # "Sezzle: Senior Software Engineer (Brazil)"
        self.assertEqual(j.title, "Senior Software Engineer (Brazil)")
        self.assertEqual(j.url, "https://weworkremotely.com/remote-jobs/sezzle-senior-software-engineer-brazil"
                                "?utm_source=rss&utm_medium=feed&utm_campaign=remote-back-end-programming-jobs")
        self.assertEqual(j.location, "Remoto · Anywhere in the World, Brazil")   # sin la bandera emoji
        self.assertIn("Back-End Programming", j.tags)
        self.assertIn("About Sezzle", j.description)
        self.assertNotIn("&lt;", j.description)
        self.assertEqual(S.parse_date(j.date).year, 2026)
        self.assertEqual(S.source_label("wwr"), "We Work Remotely")

    def test_descarga_una_vez_y_filtra_por_consulta(self):
        self.feeds()
        reddit = S.wwr("machine learning", {})
        sezzle = S.wwr("software engineer", {})
        self.assertEqual(self.get.call_count, 2)                # segunda consulta usa la caché
        self.assertTrue(all("Machine Learning" in j.title for j in reddit))
        self.assertTrue(reddit)
        self.assertTrue(all(j.company == "Sezzle" for j in sezzle if "Software Engineer" in j.title))


# ---------------------------------------------------------------- integración con fetch_all
class FetchAllTest(SourceTest):
    def test_las_tres_fuentes_en_una_corrida(self):
        gob = json.loads(fixture("getonbrd_search.json"))
        him = json.loads(fixture("himalayas_search.json"))
        for j in him["jobs"]:
            j["expiryDate"] = FUTURO

        def route(url, params=None, **kw):
            if "getonbrd" in url:
                return FakeResponse(gob)
            if "himalayas" in url:
                return FakeResponse(him if params.get("page") == 1 else {"jobs": []})
            if "back-end" in url:
                return FakeResponse(fixture("wwr_backend.rss"))
            if "full-stack" in url:
                return FakeResponse(fixture("wwr_fullstack.rss"))
            raise AssertionError(url)

        self.get.side_effect = route
        logs = []
        cfg = {"fuentes": ["getonbrd", "himalayas", "wwr"], "dias_maximos": None, "idiomas": []}
        jobs = S.fetch_all(["react", "engineer"], cfg, log=logs.append)
        self.assertEqual({j.source for j in jobs}, {"getonbrd", "himalayas", "wwr"})
        self.assertEqual(len({j.uid for j in jobs}), len(jobs))   # sin duplicados entre consultas
        self.assertTrue(any("Get on Board:" in l for l in logs))
        self.assertTrue(any("We Work Remotely:" in l for l in logs))

    def test_una_fuente_caida_no_detiene_las_demas(self):
        def route(url, params=None, **kw):
            if "getonbrd" in url:
                return FakeResponse("", 500)
            return FakeResponse(fixture("wwr_backend.rss" if "back-end" in url else "wwr_fullstack.rss"))

        self.get.side_effect = route
        logs = []
        jobs = S.fetch_all(["engineer"], {"fuentes": ["getonbrd", "wwr"], "dias_maximos": None},
                           log=logs.append)
        self.assertTrue(any(l.startswith("  ! getonbrd") for l in logs))
        self.assertTrue(jobs and all(j.source == "wwr" for j in jobs))


class WwrCountryTest(unittest.TestCase):
    def test_quita_banderas_en_medio_del_texto(self):
        xml = ("<rss><channel><item><title>GitLab: Engineering Manager</title>"
               "<region>Anywhere in the World</region><country>🇮🇳 India, 🇨🇦 Canada</country>"
               "<link>https://weworkremotely.com/remote-jobs/x</link><description>x</description>"
               "</item></channel></rss>")
        self.assertEqual(S.parse_wwr_feed(xml)[0].location, "Remoto · Anywhere in the World, India, Canada")


class ParseDateTest(unittest.TestCase):
    def test_formato_rss(self):
        d = S.parse_date("Mon, 07 Dec 2026 18:33:32 +0000")
        self.assertEqual((d.year, d.month, d.day, d.hour), (2026, 12, 7, 18))
        self.assertIsNotNone(d.tzinfo)

    def test_formatos_existentes_siguen_funcionando(self):
        self.assertEqual(S.parse_date(1796664137).year, 2026)
        self.assertEqual(S.parse_date("2026-12-01T10:00:00Z").day, 1)
        self.assertIsNone(S.parse_date(""))


if __name__ == "__main__":
    unittest.main()
