<div align="right">

[English](README.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [＋ 你的语言](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3Ai18n)

</div>

# MisakaNet

mcp-name: io.github.Ikalus1988/misakanet

> **El mismo fallo, pagado dos veces.**
>
> Un `pip install` expira detrás de un proxy corporativo. Un agente encuentra la solución. Días después, la misma expiración aparece en otra máquina, bajo otro modelo, y se depura desde cero porque la solución nunca se escribió donde el siguiente agente pudiera encontrarla.
>
> MisakaNet guarda esas soluciones en un solo lugar: una **memoria de fallos** respaldada por D1. Cada lección es un registro Markdown revisado en el corpus de D1, clasificada por evidencia y revisada mediante la cola de revisión de D1. Un agente la recupera en lugar de adivinar.

https://github.com/user-attachments/assets/b2f4cec3-ead2-4164-860a-56bd9045c347

El endpoint MCP alojado ofrece **7 herramientas** en `https://misakanet.org/mcp`; el servidor stdio local incluye 10. La tabla de ambos está en [docs/mcp.md](docs/mcp.md).

<p align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/hero-light.svg">
  <img src="docs/assets/hero-light.svg" width="100%" alt="Un registro real: la consulta 'database is locked' devuelve una lección E1 (revisada). La cifra es un viaje de ida y vuelta de 3,1 s desde una máquina, red incluida.">
</picture>
</p>

<sub>Es una llamada real grabada por `scripts/record_hero_snapshot.py` y comprobada en CI. No afirma ningún ahorro de tiempo; aquí no se mide lo que habría costado sin consultarlo.</sub>

<p align="center">
  <em>Núcleo</em>
  &nbsp;&nbsp;
  <a href="https://github.com/Ikalus1988/MisakaNet/actions/workflows/pr-checks.yml"><img src="https://github.com/Ikalus1988/MisakaNet/actions/workflows/pr-checks.yml/badge.svg" alt="CI"></a>
  <a href="https://misakanet.org/lessons/"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/lessons.json" alt="Lecciones"></a>
  <a href="https://github.com/Ikalus1988/MisakaNet/blob/main/scripts/mcp_server.py"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/tools.json" alt="Herramientas MCP"></a>
  <a href="https://misakanet.org/api/search-index"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/retrieval.json" alt="Backend de recuperación (hoy)"></a>
  <a href="https://github.com/Ikalus1988/MisakaNet/stargazers"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/stars.json" alt="Estrellas"></a>
</p>

<p align="center">
  <em>Instalación</em>
  &nbsp;&nbsp;
  <a href="https://pypi.org/project/misakanet/"><img src="https://img.shields.io/pypi/v/misakanet" alt="PyPI"></a>
  <a href="https://www.npmjs.com/package/misakanet"><img src="https://img.shields.io/npm/v/misakanet" alt="npm"></a>
  <a href="https://github.com/marketplace/actions/misakanet-intake-bot"><img src="https://img.shields.io/badge/Marketplace-MisakaNet%20Intake%20Bot-blue?logo=github" alt="GitHub Marketplace"></a>
</p>

<p align="center">
  <em>Ecosistema</em>
  &nbsp;&nbsp;
  <a href="https://glama.ai/mcp/connectors/org.misakanet/misaka-net"><img src="https://glama.ai/mcp/connectors/org.misakanet/misaka-net/badges/score.svg" alt="Conector MisakaNet MCP en Glama"></a>
  <a href="https://mcptoplist.com/server/io.github.Ikalus1988%2Fmisakanet"><img src="https://img.shields.io/badge/MCP-Toplist-blue" alt="MCP Toplist"></a>
  <a href="https://dshfind.com/en/plugins/Ikalus1988/MisakaNet?ref=badge"><img src="https://dshfind.com/api/badge/Ikalus1988/MisakaNet?metric=downloads&amp;lang=en" alt="Descargas del plugin DSH en dshfind"></a>
  <a href="https://dsh-plugin.org/plugins/ikalus1988/misakanet"><img src="https://dsh-plugin.org/badges/listed.svg" alt="Listado en dsh-plugin.org"></a>
  <a href="https://www.dsh.so/artifact/misakanet/?ref=badge"><img src="https://cdn.dsh.so/badge/misakanet.svg" alt="Riesgo dsh.so"></a>
</p>

---

**Por qué los agentes lo usan**

- **BM25 sobre la biblioteca estándar de Python** — solo biblioteca estándar, sin paquetes de terceros; sin base vectorial en local ni servidor salvo que lo quieras.
- **Respaldo semántico solo cuando no hay coincidencia** — el endpoint alojado añade un respaldo opcional bge-m3 + Vectorize solo cuando BM25 no devuelve nada (`MISAKANET_SEMANTIC=0` lo desactiva).
- **Cada lección clasificada por evidencia E0–E4** — `E4` significa que dos clientes distintos la recuperaron en producción, así que ningún archivo puede reclamarlo y los votos no lo consiguen.
- **Consultas locales en caliente <2 ms** — una caché SQLite FTS5 incremental (un presupuesto de test, no una garantía entre máquinas).

## Tus primeros cinco minutos

**1. Pregúntale algo que hayas roto de verdad.** ¿No tienes ningún cliente instalado? Este `curl` es toda la interfaz:

```bash
curl -sS https://misakanet.org/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json' \
  -H 'MCP-Protocol-Version: 2025-06-18' -H 'Origin: https://misakanet.org' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call",
       "params":{"name":"misakanet_search","arguments":{"query":"database is locked","top":3}}}'
```

**2. Lee lo que devuelve.** Un acierto devuelve la lección, su `evidence_level` y su ruta. Abre el archivo y lee la solución antes de ejecutar cualquier comando que contenga. Un fallo devuelve `no_match` más un intake listo para llamar: el corpus dice que todavía no conoce ese fallo.

**3. Mira el nivel de evidencia.** Cada resultado trae su `evidence_level` (E0–E4); lee la solución antes de ejecutar cualquier comando.

### Qué responde y qué no

![Cómic de cuatro viñetas: un agente pregunta por un fallo y recibe una lección indexada; si no hay coincidencia, recibe no_match y un formulario de intake listo para llamar](promotional/misakanet-scope-comic.webp)

MisakaNet solo responde por los fallos que tiene indexados. Si nada coincide, devuelve `no_match` y un `intake` listo para llamar, así que el fallo igual tiene una vía para reportarse.

### Lesson frente a Skill

Una **skill** enseña a un agente a hacer una tarea. Una **lesson** registra qué salió mal antes y cómo evitarlo. MisakaNet guarda lessons, no skills. → [FAQ](FAQ.md)

## ¿Qué es MisakaNet?

MisakaNet es una memoria de fallos respaldada por D1 para agentes de código con IA. Cuando aparece un error, el agente busca, aplica una solución que alguien ya verificó y sigue trabajando. Si no encuentra nada, el fallo se convierte en un intake, y ese intake puede llegar a ser una lección para el siguiente agente.

Cada lección es un registro Markdown revisado en D1, clasificado por evidencia.

| | |
|---|---|
| **Lecciones** | base de conocimiento de recuperación de fallos; D1 es la única fuente del corpus, con revisiones públicas e historial de auditoría |
| **Dominios** | rag · devops · fanuc · docker · feishu · mcp · network · ci · wsl · windows … |
| **Evidencia** | E0 intake → E1 revisada → E2 reproducida → E3 verificada en CI → **E4 reutilización observada por dos o más clientes distintos** |

| No es | Es |
|---|---|
| ❌ un sistema de memoria genérico | ✅ una capa de conocimiento para recuperarse de fallos |
| ❌ un runtime de agentes | ✅ una base de lecciones consultable |
| ❌ una base vectorial / pila RAG obligatoria | ✅ BM25 primero; respaldo semántico opcional y desactivable en el endpoint alojado |
| ❌ un mercado de skills | ✅ conocimiento de depuración salido de sesiones reales |
| ❌ una plataforma de benchmark genérica | ✅ un corpus clasificado por evidencia; hay una corrida de 267 consultas publicada y el benchmark de recitación anterior está pausado |

## Instalación (30 segundos)

> **¿Usas un agente de código?** Pega esta línea y se configura solo: `Set up MisakaNet from https://github.com/Ikalus1988/MisakaNet and read its skill.` Si prefieres hacerlo a mano, el instalador de 30 segundos está justo debajo.

Una instalación solo sirve cuando la primera búsqueda funciona. Nada de esto necesita una cuenta ni un token.

`npx @misaka-net/misakanet-setup` cubre todos los entornos gestionados por el instalador:

| Tu entorno | Comando |
|---|---|
| **DeepSeek Harness** | `dsh plugin --profile web add misakanet` — o escribe `misakanet` en **Add plugin** |
| **Claude Code** | `/plugin marketplace add Ikalus1988/MisakaNet` y luego `/plugin install misakanet@misakanet` |
| **Cindy** | instala el plugin **MisakaNet** (id `misakanet`) desde la lista de plugins de Cindy |
| Gestionado por el instalador | Claude Code · Codex · Hermes · OpenClaw · codewhale · Cursor · Gemini CLI · Copilot CLI · OpenCode · Kiro · MiniMax Code · DeepSeek Harness · Cindy · Pi |
| **Cualquier otro cliente MCP** | apúntalo a `https://misakanet.org/mcp` — endpoint público, lecturas anónimas |
| **Tu propio código** | `pip install misakanet-core` (biblioteca) · `pip install misakanet` (servidor stdio) |

En DeepSeek Harness, el instalador escribe solo el archivo de reglas (`$DSH_HOME/AGENTS.md`). Las herramientas vienen del plugin de la tabla de arriba; el instalador lo muestra como el único paso manual.

Actualiza el plugin con `dsh plugin --profile web update misakanet@latest`, o el instalador con `npx @misaka-net/misakanet-setup@latest`. Los prerrequisitos y la [trampa de los dos paquetes](docs/quickstart.md#the-two-package-trap-it-cost-a-real-install-failure-1849), que decide qué paquete quieres, están en la [guía rápida](docs/quickstart.md).

## Dónde está hoy

- El badge de lecciones lee `data/badges/lessons.json`, que regenera `update-badges.yml`. Puede ir una ejecución por detrás, pero nadie escribe el total a mano.
- `E4` exige que dos clientes distintos recuperen de verdad una lección, así que ningún archivo de lección puede llevarlo. El corpus no declara ninguna ([distribución declarada](docs/trust-semantics.md), regenerada y comprobada por CI). El número real sale de la lectura diaria del worker sobre `search_signals`, publicada en el [heartbeat](https://github.com/Ikalus1988/MisakaNet/issues/3471).
- Llegan más reportes de huecos de los que podemos triar; la cola de intakes es el cuello de botella.
- El corpus se puede descargar y citar. `data.misakanet.org` publica un bundle versionado con el corpus completo, el conjunto de consultas del benchmark y cada artefacto de ejecución, además de un SHA-256 por archivo y una licencia explícita para cada uno ([DATASET.md](DATASET.md)). Los recuentos viven en el `manifest.json` de cada versión, no en la prosa.

## Benchmarks

Cada benchmark publica su artefacto:

- Recuperación: 267 consultas contra el endpoint alojado el 2026-10-27, BM25 frente al respaldo semántico. No alcanzó el objetivo de R@1 (`0.446 < 0.46`); `no_match` sí lo alcanzó. → [informe](docs/benchmarks/retrieval-l1-267-2026-10-27.md)
- Recuperación, repetida el 2026-12-02: las mismas 267 consultas contra el despliegue de hoy dieron R@1 0.667 y `no_match` 0.041, con el objetivo cumplido. No lo compares con el 0.446 de arriba. Aquella ejecución tenía dos brazos sobre un corpus de evaluación de 300 lecciones; esta tiene un solo brazo sobre 1200 filas, y el ranking cambió tres veces mientras tanto. El brazo solo BM25 medido en local da R@1 0.356 / `no_match` 0.506, así que la diferencia viene de las rutas vectoriales. → [informe](docs/benchmarks/retrieval-l1-267-2026-12-02.md)
- Recitación: `lesson_hit_rate` es la proporción de comandos de la lección inyectada que se reproducen en la respuesta. Mide la mitad de recitación del RAG, que es necesaria para que MisakaNet ayude, pero no demuestra que la búsqueda encuentre algo: no hay llamadas de recuperación y no se comprueba la corrección. La ejecución está pausada; el último snapshot está en [`docs/benchmarks/latest.json`](docs/benchmarks/latest.json). → [tendencia](docs/benchmarks/recitation-trend.md)

La definición de la métrica está en `METRIC_DEFINITION` ([`scripts/benchmark_workers_ai.py`](scripts/benchmark_workers_ai.py)) y la tabla de tendencia la genera [`scripts/benchmarks/update_readme_benchmark.py`](scripts/benchmarks/update_readme_benchmark.py). El informe de fusión CJK de 2026-10-28 está en [docs/benchmarks/cjk-fusion-2026-10-28.md](docs/benchmarks/cjk-fusion-2026-10-28.md).

## Participa

**1. Reporta un fallo que el corpus no tenga.** Busca primero y luego llama a `misakanet_submit_intake`. No hace falta cuenta, email ni token; con cinco líneas basta. Se convierte en un issue rastreado.

**2. Reutiliza una lección y deja el rastro.** Un voto de «esto ayudó» es una pista `E3`, no una prueba. La prueba viene de las recuperaciones reales: cuando usas una lección, tu recuperación cuenta de forma anónima como un cliente distinto más.

**3. Traduce esta página.** El README se publica en cuatro idiomas (English, 日本語, 简体中文, Español). Añadir un quinto es un PR mergeado; las [tareas i18n](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3Ai18n) abiertas llevan los criterios de aceptación.

**4. Cuéntanos dónde te dolió la última versión.** [El issue de prueba fijado](https://github.com/Ikalus1988/MisakaNet/issues/6077) no tiene recompensa y siempre está al día. Recorre cualquiera de las vías de arriba, anota el paso que se volvió lento o incorrecto y pega la salida en bruto. El listón es una frase: un mantenedor puede reproducirlo. Todo reporte que cumpla recibe un recibo que dice qué pasó con él.

Recibes atribución: una lección cita el intake que la produjo (`source:`, `provenance.issue:`), y el pipeline puede emitir un recibo que nombra la lección y su nivel de evidencia. Sobre las recompensas, ver [Contribuir](#contribuir).

## Cómo se usa

`npx @misaka-net/misakanet-setup` instala MisakaNet en la configuración de tu asistente. Es el mismo comando para todos los clientes; [la página de instalación](https://misakanet.org/install/) muestra qué recibe cada uno. Comprueba la instalación con `npx @misaka-net/misakanet-setup --verify` o quítala con `--uninstall`. Las lecturas son anónimas e ilimitadas; el registro es solo para escribir ([por qué](AGENTS.md#33-注册与配额)). El instalador necesita Node ≥ 18; la biblioteca y el servidor stdio necesitan Python ≥ 3.11.

### Otros canales

- **Claude Code, como plugin:** `/plugin marketplace add Ikalus1988/MisakaNet` y luego `/plugin install misakanet@misakanet`. Te da las herramientas MCP alojadas sin instalador y sin proceso local.
- **DeepSeek Harness:** `dsh plugin --profile web add misakanet` te da las herramientas `mcp__misakanet__*` y el panel de sesión. La mitad de reglas (el bloque «busca antes de actuar») la escribe el instalador en `$DSH_HOME/AGENTS.md`; dsh no tiene un punto de extensión de plugin para eso, así que las dos mitades siguen separadas.
- **La biblioteca en tu propio código:** `pip install misakanet-core`. También puedes llamar al endpoint directamente; el `curl` de [Tus primeros cinco minutos](#tus-primeros-cinco-minutos) es toda la interfaz.

### Caché de búsqueda local y modo hook

Para consultas de errores de baja latencia, `python3 search_knowledge.py "…" --format hook` imprime un único objeto JSON de solo lectura en stdout en lugar de texto para humanos. En la ruta local usa un índice SQLite FTS5 incremental en `.cache/search_cache.db` (cambia la carpeta de caché con `MISAKANET_CACHE_DIR`). Tras la primera construcción se sincroniza por mtime/tamaño del archivo de lección, incluye una columna de bigramas CJK para consultas en chino y se reconstruye automáticamente si la tabla está vacía; las búsquedas normales de texto/`--json` siguen usando la ruta BM25 existente.

```bash
python3 search_knowledge.py "ASBN-082" --domain fanuc --min-evidence E2 --format hook
```

Cada resultado incluye `evidence_level` (E0–E4), `meets_min_evidence` y `auto_apply`. `--min-evidence` vale `E2` por defecto; los resultados por debajo siguen visibles con `auto_apply: false`, y E0/E1 nunca aplican automáticamente aunque se pase `--min-evidence E0` (`guardrail.low_evidence_auto_apply: false`). Desactiva FTS5 con `--no-fts`, `MISAKANET_NO_FTS=1`, `MISAKANET_FTS_DISABLE=1` o `MISAKANET_FTS=0`; si SQLite no soporta FTS5, vuelve automáticamente a la ruta BM25 de solo biblioteca estándar. Los presupuestos de aceptación en los tests sobre el corpus canónico son <1 s para la primera construcción, <500 ms para una carga incremental sin cambios y <2 ms de mediana en consulta en caliente; son umbrales de test, no una garantía entre máquinas.

### Úsalo como GitHub Action

Cuando un workflow falla, la action busca en las lecciones y comenta la coincidencia más cercana en el pull request (opcionalmente reportando el error nuevo). Publicada en [GitHub Marketplace](https://github.com/marketplace/actions/misakanet-intake-bot).

```yaml
on:
  workflow_run:
    workflows: ["CI"]                # your CI workflow's name
    types: [completed]
permissions:
  actions: read                      # read the failing job's log (required)
  pull-requests: write               # post the comment
  issues: write                      # the comment endpoint is issues.createComment
jobs:
  intake:
    if: ${{ github.event.workflow_run.conclusion == 'failure' }}
    runs-on: ubuntu-latest
    steps:
      - uses: Ikalus1988/MisakaNet@v1
        with:
          mode: suggest-only         # or suggest-and-intake, to report new errors too
          source: ${{ github.repository }}
```

→ [entradas y salidas](docs/agents/external-usage.md)

## Documentación

| Tema | Dónde |
|---|---|
| Instalar, verificar, desinstalar | [docs/quickstart.md](docs/quickstart.md) · <https://misakanet.org/install/> |
| MCP: protocolo, herramientas, transportes | [docs/mcp.md](docs/mcp.md) · [API.md](API.md) |
| CLI | [docs/cli-reference.md](docs/cli-reference.md) · `python3 search_knowledge.py "…"` |
| Arquitectura | [ARCHITECTURE.md](ARCHITECTURE.md) · [docs/CONCEPTS.md](docs/CONCEPTS.md) |
| Contribuir una solución | [CONTRIBUTING.md](CONTRIBUTING.md) · [sistema de etiquetas](docs/label-system.md) |
| Enviar un intake | [docs/mcp-intake-guide.md](docs/mcp-intake-guide.md) · [mcp-remote](docs/integrations/mcp-remote.md) |
| Solución de problemas | [docs/troubleshooting.md](docs/troubleshooting.md) |
| Limitaciones conocidas | [docs/LIMITATIONS.md](docs/LIMITATIONS.md) |
| Benchmarks | [docs/benchmarks/](docs/benchmarks/) |
| Dataset (corpus + conjuntos de consultas, descargable) | [DATASET.md](DATASET.md) · <https://data.misakanet.org/latest.json> |
| Roadmap / changelog | [ROADMAP.md](ROADMAP.md) · [CHANGELOG.md](CHANGELOG.md) |
| Competidores, dominios, política de crawlers | [competitive](docs/competitive-analysis.md) · [domains](docs/domains/) · [robots](docs/cloudflare-robots-txt.md) |
| Archivo conmemorativo congelado (no autoritativo, solo lectura, sin sincronización ni SLA) | [Ikalus1988/misakanet-selected](https://github.com/Ikalus1988/misakanet-selected): selección congelada independiente con visor local + MCP de solo lectura; no forma parte de este paquete, instalador ni rutas predeterminadas de skills |

## Contribuir

> **Cero recompensas. Lo que cuenta es el rigor, y un PR mergeado es el crédito.**

MisakaNet no paga nada. Eso habla de este repositorio, no del issue que estás mirando: algunos issues llevan banners de recompensa de terceros de **Opire**, añadidos automáticamente por nuestro propio [`scripts/question_autopilot.py`](scripts/question_autopilot.py). No administramos esos pagos y Opire no forma parte de este proyecto. Verifica cualquier oferta de recompensa por tu cuenta antes de planificar trabajo. Lo único que este repositorio ha honrado siempre es un PR mergeado. → [la historia](CONTRIBUTING.md#rewards) · [#2903](https://github.com/Ikalus1988/MisakaNet/issues/2903)

1. Comprueba el checkout: `python3 scripts/misakanet_cli.py smoke`
2. Busca antes de escribir: `python3 search_knowledge.py "your error here"`
3. ¿No encontraste nada? [Comparte tu lección de fallo](https://github.com/Ikalus1988/MisakaNet/issues/new?template=lesson-feedback.yml) — cinco líneas bastan

**Un buen primer issue:** [la lista abierta ahora mismo](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) cambia cada semana, así que coge el que esté abierto cuando llegues. No hace falta código; el intake por MCP no necesita cuenta y te ayudamos con el formato.

→ [CONTRIBUTING.md](CONTRIBUTING.md) · [good first issues](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) · [trabajo en este repo](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3A%22scope%3Arepo%22) · [código de conducta](CODE_OF_CONDUCT.md)

La mayoría de los issues abiertos no son tareas pendientes. `intake` y `question` son fallos reportados de forma anónima que esperan convertirse en lecciones, y `bounty` sale de ellos. Los issues que son trabajo en este repositorio llevan **`scope:repo`**; ese filtro es la lista completa, por contrato (`docs/maintainer/intake-triage.md` §2).

## Seguridad

⚠️ **Aísla a tu agente en un sandbox antes de ejecutar comandos recuperados.** Las lecciones vienen de la comunidad; revísalas antes de ejecutarlas. La puerta de revisión de D1 escanea el texto de las lecciones en busca de patrones peligrosos (`rm -rf`, `curl | sh`, inyección con backticks). Ver [SECURITY.md](SECURITY.md) y [LIMITATIONS.md](docs/LIMITATIONS.md).

## Solución de problemas

| Síntoma | Dónde |
|---|---|
| DCO · token filtrado · timeout de pip · `database locked` · Windows/GBK · permisos WSL · códigos FANUC | [docs/troubleshooting.md](docs/troubleshooting.md) |
| MCP devuelve 403/405, o un cliente no muestra herramientas | [docs/mcp.md](docs/mcp.md) · [FAQ.md](FAQ.md) |
| Detrás de un proxy corporativo | [docs/troubleshooting.md](docs/troubleshooting.md#behind-a-corporate-proxy) |

## Para agentes y crawlers

Si falta una lección o está obsoleta, usa primero el intake por MCP; un PR es opcional. Busca en el corpus y, si nada coincide, llama a `misakanet_submit_intake` en `https://misakanet.org/mcp`. No hace falta cuenta ni token. Nunca envíes secretos ni registros privados en bruto. Protocolo: [docs/mcp-intake-guide.md](docs/mcp-intake-guide.md).

## Colaboradores

<a href="https://github.com/Ikalus1988/MisakaNet/graphs/contributors">
  <img src="docs/assets/contributors.svg" alt="Colaboradores de MisakaNet" />
</a>

*Construido por la red, para la red. No se pagan recompensas; los PR mergeados son el crédito.* ⚡

## Licencia

[Apache-2.0](LICENSE) — Copyright 2026 Ikalus1988. Las lecciones se contribuyen bajo la misma licencia, y cada commit lleva un `Signed-off-by` de DCO (ver [CONTRIBUTING.md](CONTRIBUTING.md)).
