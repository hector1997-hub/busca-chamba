# JobMatch — ofertas compatibles + hoja de vida adaptada con LLM

A partir de tu hoja de vida, el programa:

1. **Lee tu CV** (PDF, DOCX, TXT o MD) y el LLM extrae tu perfil: habilidades, nivel y consultas de búsqueda.
2. **Busca ofertas** de empleo remoto (Remotive, RemoteOK, Arbeitnow, Jobicy, Himalayas, We Work Remotely), empleo tech en LATAM (Get on Board), portales de empresas y proyectos freelance (Freelancer.com), todo con APIs públicas o feeds RSS.
3. **Prefiltra gratis** con TF-IDF + coincidencia de habilidades, para que solo las mejores lleguen al LLM (ahorra dinero).
4. **Califica con el LLM** (0–100) de forma realista: razones, requisitos que faltan, requisitos excluyentes y palabras clave ATS.
5. **Adapta tu CV** a cada oferta que supere el puntaje mínimo → `.docx` (apto para ATS) + `.md` con los cambios y las brechas + carta de presentación o propuesta freelance. Lo escribe en el idioma de la oferta.
6. **Genera un reporte** `reporte.html` + `resultados.csv` y guarda un historial (SQLite), así la siguiente corrida solo evalúa ofertas nuevas.

> **Regla de honestidad:** el prompt prohíbe inventar experiencia o habilidades. Además, `honesty_check` marca con ⚠ cualquier habilidad o empresa de la versión adaptada que no aparezca en tu CV original. **Revisa siempre cada CV antes de enviarlo.**

## Instalación

```bash
cd jobmatch
python -m venv .venv
# Windows: .venv\Scripts\activate    |   Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # y pon tu API key
```

## Uso

```bash
python main.py --demo                 # prueba todo sin API key (puntajes de ejemplo)
python main.py --cv "C:/ruta/mi_cv.pdf"
python main.py --solo-buscar          # buscar y calificar, sin generar CVs
python main.py --reevaluar            # ignorar el historial
```

Los resultados quedan en `salida/<fecha>/`: `reporte.html`, `resultados.csv`, `perfil.json` y `cvs_adaptados/`.

## Propuestas para proyectos freelance

Cuando un proyecto freelance supera el puntaje mínimo, en `propuestas_freelance/` se generan tres archivos:
- `*_mensaje.txt`: el mensaje para el cliente, listo para copiar y pegar en la plataforma.
- `*_propuesta.md`: lo que entendió del proyecto, el enfoque, los hitos con horas, el precio, preguntas para el cliente, supuestos y una alternativa de alcance reducido.
- `*_propuesta.json`: los mismos datos en formato estructurado.

El LLM estima los hitos y las horas. El **precio lo calcula el código**: horas × `margen_imprevistos` × `tarifa_hora`, redondeado a múltiplos de 5. Luego lo compara con el presupuesto del cliente:
- si tu precio supera el máximo del cliente, propone ese máximo y te sugiere un alcance reducido;
- si queda por debajo del mínimo, lo sube al mínimo;
- si las monedas son distintas, te avisa para que revises la conversión.

Las tecnologías de la propuesta que no estén en tu CV salen marcadas con ⚠. **Nada se envía automáticamente**: revisa la propuesta y envíala tú.

Configúralo en `config.yaml → freelance` (tarifa, moneda, horas por día, margen).

## CV adaptado en LaTeX (opcional)

Además del `.docx`, el programa puede generar cada CV adaptado en LaTeX con la plantilla Plasmati, ya ajustada para ATS (sin ligaduras, sin cortar palabras con guion y con las habilidades en texto plano). Se activa en `config.yaml → salida → latex`:

```yaml
  latex:
    activar: true        # genera el .tex junto al .docx
    fuente: fontin       # fontin (debe estar instalada en el sistema) | default (Latin Modern)
    compilar: true       # compila a PDF con xelatex (MiKTeX o TeX Live)
    una_pagina: true     # pide al LLM una versión corta, de una página
```

- Los archivos salen en `cvs_adaptados/` con el mismo nombre que el `.docx`: `.tex` y, si compila, `.pdf`.
- Si `xelatex` no está instalado o falla (por ejemplo, porque falta la fuente Fontin), igual se guarda el `.tex` y aparece una advertencia en el `.md`. Puedes compilarlo después a mano o en Overleaf.
- Si el PDF queda de más de una página, también sale una advertencia para que recortes viñetas.
- `una_pagina: true` le pide al LLM máximo 6 viñetas en el cargo actual y 3 en los anteriores.

## Filtro por idioma

En `config.yaml → busqueda → idiomas` pones los idiomas que aceptas (`es`, `en`, `pt`, `de`, `fr`). Por ejemplo, `[es]` deja solo ofertas en español y `[]` las deja todas. El idioma se detecta sin LLM, así que no cuesta nada. Si una oferta es muy corta y no se puede detectar, se deja pasar. El idioma también sale en el reporte y define en qué idioma se escribe el CV adaptado.

## Proveedores de LLM (`config.yaml → llm`)

| provider    | variable en `.env`   | notas |
|-------------|----------------------|-------|
| `anthropic` | `ANTHROPIC_API_KEY`  | Claude. `claude-haiku-5-5` sale más barato para muchas ofertas |
| `openai`    | `OPENAI_API_KEY`     | También sirve para APIs compatibles (Groq, OpenRouter, DeepSeek) cambiando `base_url` y `model` |
| `gemini`    | `GEMINI_API_KEY`     | Google AI Studio tiene un nivel gratuito |
| `ollama`    | —                    | Local y gratis (`ollama pull llama3.1`); más lento y de menor calidad |

**Costo aproximado por corrida:** 1 llamada de perfil + `top_prefiltro` calificaciones + `max_adaptaciones` adaptaciones. Con los valores por defecto son unas 36 llamadas.

## Get on Board, Himalayas y We Work Remotely: reglas de uso

Estas tres fuentes son de uso personal: el reporte es para ti y no se debe publicar ni reenviar a otros portales. Ninguna necesita API key. Cuando una API responde 429 (demasiadas peticiones), el programa espera lo que indique su `Retry-After` y reintenta hasta 2 veces. Si pide esperar más de 2 minutos, omite esa fuente en la corrida y sigue con las demás.

| Fuente (`fuentes`) | Qué trae | Reglas que respeta el programa |
|---|---|---|
| `getonbrd`: [Get on Board](https://www.getonbrd.com) | Empleo tech en LATAM, en español e inglés, con salario en USD/mes cuando la empresa lo publica | Enlaza cada oferta a su `public_url` y en el reporte aparece como "Get on Board". Pausa de 1 s entre páginas y máximo 5 páginas por consulta. No se encontraron límites ni términos publicados para la API: su documentación ([getonbrd.com/api-doc.html](https://getonbrd.com/api-doc.html)) solo se ve en el navegador. Para probar sin tocar producción, usa el sandbox con `getonbrd_api: https://sandbox.getonbrd.dev/api/v0`. |
| `himalayas`: [Himalayas](https://himalayas.app) | Empleo remoto abierto a un país (`himalayas_pais`, por defecto Colombia) | Según [su documentación](https://himalayas.app/docs/remote-jobs-api): el enlace de cada oferta es su `applicationLink`, sin cambios, que además da el crédito a himalayas.app. Descarta las ofertas vencidas. Pide páginas hasta llegar a una vacía o a `max_por_fuente`, con pausa de 1 s. Sin API key comparte un cupo público de peticiones con todos los usuarios, así que no conviene correr el programa muchas veces seguidas. Prohíbe pasar las ofertas a otros portales, agregadores, Google Jobs o LinkedIn Jobs. |
| `wwr`: [We Work Remotely](https://weworkremotely.com) | Empleo remoto en programación back-end y full-stack, desde sus feeds RSS | Enlaza cada oferta a su enlace original del feed. Descarga cada feed una sola vez por corrida y filtra las consultas localmente. El feed declara `ttl` de 60 minutos, así que no tiene sentido consultarlo más de una vez por hora. Sus términos no se pudieron leer de forma automática (el sitio responde 403); revísalos en el navegador si vas a darle otro uso. |

## Portales de empresas (fuente `empresas`)

Muchas empresas publican sus vacantes en una plataforma de reclutamiento con API pública: Greenhouse, Lever, Ashby, SmartRecruiters o Workable. La fuente `empresas` lee directamente los portales de las empresas listadas en [`empresas.yaml`](empresas.yaml), que trae más de 30 empresas con vacantes en Colombia o abiertas a LATAM (Addi, Nubank, Clara, CI&T, Endava, Bosch, Experian, Truelogic, entre otras).

- Para agregar una empresa, busca la URL de su portal de vacantes. Si es algo como `jobs.lever.co/<id>` o `jobs.ashbyhq.com/<id>`, agrega una línea con la plataforma y el `id`.
- Las empresas grandes publican vacantes de todo el mundo, así que solo se dejan las de Colombia y LATAM. Cambia las ubicaciones con `busqueda → ubicaciones_empresas`, o por empresa con `ubicaciones`.
- Empresas como Accenture (Workday) o Pragma no tienen API pública utilizable. Sus ofertas se pueden pegar a mano en el archivo de ofertas (ver abajo).

## Ofertas de Colombia / LinkedIn / Computrabajo

Esos sitios no tienen API pública, y sus términos prohíben el scraping automatizado, así que no vienen incluidos. Si una oferta de ahí te interesa, pégala en un JSON con el formato de `ejemplos/ofertas_ejemplo.json` y agrega `archivo` a `fuentes`. El programa la califica y adapta igual que las demás.

Para agregar otra fuente, escribe una función `fuente(query, cfg) -> list[Job]` en `jobmatch/sources.py` y regístrala en `SOURCES`.

## Pruebas

Las pruebas de las fuentes no usan la red: trabajan con respuestas reales guardadas en `tests/fixtures/`.

```bash
python -m unittest discover -s tests -t . -v
```

## Ejecución automática

- **Windows:** Programador de tareas → acción `ruta\.venv\Scripts\python.exe` con argumento `ruta\main.py`, todos los días.
- **Linux/Mac (cron):** `0 8 * * * cd /ruta/jobmatch && .venv/bin/python main.py >> log.txt 2>&1`

## Estructura

```
main.py                 orquestador (CLI)
config.yaml             configuración
empresas.yaml           empresas cuyos portales se consultan (fuente "empresas")
jobmatch/cv_reader.py   lectura de PDF/DOCX/TXT
jobmatch/llm.py         cliente HTTP para Anthropic/OpenAI/Gemini/Ollama + modo demo
jobmatch/sources.py     fuentes de ofertas
tests/                  pruebas sin red de las fuentes (con respuestas guardadas en tests/fixtures/)
jobmatch/matcher.py     perfil, prefiltro TF-IDF y calificación con LLM
jobmatch/tailor.py      adaptación del CV, verificación de honestidad y exportación DOCX/MD
jobmatch/latex_export.py exportación del CV adaptado a LaTeX y compilación a PDF
jobmatch/storage.py     historial SQLite
jobmatch/report.py      reporte HTML y CSV
```
