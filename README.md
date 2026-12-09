# Farmville, VA Market Agent

A RAG agent that keeps track of the Farmville, Virginia real-estate market (Town of Farmville, ZIP 23901, Prince Edward County). It pulls public APIs and web pages, indexes them in a vector database, stores numbers as time series, flags what changed, and answers questions through an LLM with tools.

```
 sources ──► fetch ──► chunk + embed ──► vector DB (Chroma / local)  ──┐
   │                                                                   ├──► LLM agent (tools) ──► answers, briefings, alerts
   └──────► metrics ──► SQLite time series ──► change detection ───────┘
```

## What it pulls

| Source | How | Gives you |
|---|---|---|
| Town of Farmville GIS & Maps, Comprehensive Plan, PUD, Zoning, Agendas, Bids pages | direct fetch | Indexed text and links; **page-change alerts** (new agendas, rezonings, RFPs) |
| Town zoning and land-use PDFs | direct fetch + pypdf | Searchable map text |
| Town ArcGIS Experience map | ArcGIS REST | Layer inventory plus **feature counts over time** (parcels, structures, address points; new counts suggest new construction) |
| Town GIS layers (parcels, buildings, addresses, districts, water and sewer mains) | ArcGIS REST, saved as GeoJSON in `data/gis/` | A **searchable description of every parcel** in the vector DB, zone and district summaries, and exact spatial queries through the `gis_query` tool (see below) |
| Redfin housing-market page | fetch, with HasData fallback | Page text plus LLM-extracted metrics (median sale price, DOM, sale-to-list...) |
| Realtor.com local market page | fetch, with HasData fallback (blocks plain bots) | Page text plus LLM-extracted metrics |
| Realtor.com research CSVs (ZIP 23901 and county) | free S3 download | Monthly median list price, inventory, DOM, price cuts, pending |
| Zillow ZHVI (ZIP 23901) | free CSV | Monthly home-value index |
| FRED `MORTGAGE30US` | free CSV | 30-yr mortgage rate |
| Census ACS 5-yr (ZCTA 23901) | free API | Median value, income, rent, tenure, vacancy |
| Redfin Data Center city tracker | free (large) TSV | Monthly closed-sale stats (off by default) |
| Farmville Herald and Google News RSS | free RSS | Local news on development, data center, rezoning |
| Farmville Area Chamber of Commerce news and events pages | direct fetch | Page-change alerts (new events, business news) |
| `imports/listings/*.csv` | you add rows | Hand-collected listings, counts and median asking price per acre |
| HasData Google News and Redfin listings | paid API (optional) | Time-filtered news, live active-listing snapshots |

You can add any URL, RSS feed or PDF in `config.yaml` without writing code.

## GIS: shapes and embeddings

The town's ArcGIS layers are used two ways, linked by parcel number:

- **Embedded (meaning):** every parcel gets a one-paragraph description (size, zoning, land use, vacant or built, districts it sits in, distance from downtown, nearest water and sewer main, owner) that goes into the vector DB with tag `gis_parcel`; zone, district and address summaries use tag `gis_summary`. Vague questions ("large commercial lots near downtown") find parcels by meaning through `search_knowledge`.
- **Measured (geometry):** the layers are saved as GeoJSON in `data/gis/` and queried with shapely by the `gis_query` tool: acreage, zoning, district membership, vacant or built, owner, distance from a place, and distance to water and sewer mains. Anything that needs a measurement goes here, not to embeddings.

Settings are in the `gis:` block of `config.yaml` (layers to download, owner names on or off, extra places to measure from). Notes:

- The town's map also links Louisa County's GIS and a DEV copy of its own services. `service_include` keeps only the town's live service, so feature counts and parcels are Farmville's.
- The town's Historic District and Main Street District layers are georeferenced wrongly (they plot in western China). The download re-projects them from Virginia South State Plane and keeps them only if they then land inside the town. This needs `pyproj`; without it those two layers are skipped.
- Town GIS is compiled data, not a legal survey. Owner mailing street addresses are never stored in descriptions, only the city, state and ZIP.

## Customer discovery

Interviews with commercial real estate professionals shape what the agent should do. Six are done and five more are planned. The
themes, how the agent lines up with them and the open ideas are in [`docs/customer-discovery/`](docs/customer-discovery/README.md).
The original notes are in the same folder as a PDF. They name the people interviewed, so keep the repository private.

## Prompts and project rules

- `prompts/system_prompt.md` is the agent's system prompt. Edit it on GitHub to change how the agent answers; no code change needed.
- `CLAUDE.md` holds the rules for the AI that builds the project, and `CHANGELOG.md` records changes and decisions.
- `docs/stack-diagram.png` is the architecture diagram (the owner's version 3). An earlier redraw is kept next to it for reference only.

## Chat window (OpenWebUI)

`python -m fmv serve` exposes the agent as an OpenAI-compatible chat model, so OpenWebUI can use it. Tool lookups appear as short quoted lines before each answer.

```bash
cp .env.example .env     # add ANTHROPIC_API_KEY and a long random FMV_SERVER_KEY
docker compose run --rm fmv sh -c "python -m fmv seed && python -m fmv refresh"   # fill ./data once
docker compose up -d     # chat at http://localhost:3000
```

The server only listens on localhost unless `FMV_SERVER_KEY` is set. In OpenWebUI, set the Task Model to something cheap or turn off automatic chat titles, since those background requests also go to the agent. The docker setup has not been run end to end; the server itself has been tested against a stand-in model.

## Listings you collect by hand

CoStar needs a paid license, and LoopNet, Crexi, CommercialCafe, LandSearch and Land.com block automated readers, so the agent does not scrape them. Put rows in `imports/listings/*.csv` (see `_template.csv` and the README there). The daily run indexes them, logs new listings as events and tracks the median asking price per acre per source.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # add ANTHROPIC_API_KEY (or OpenAI / use Ollama), optionally HASDATA_API_KEY
python -m fmv seed                # loads the starter knowledge pulled 2026-11-03
python -m fmv refresh             # first live pull of every source
python -m fmv chat                # talk to it
```

Try asking it:
- "What changed in the Farmville market this week?"
- "Compare Redfin's and Realtor.com's view of days on market and explain the gap."
- "What's the status of the HIT Park / AVAIO data center and how could it affect housing demand?"
- "Any rezoning or PUD items on the town agenda?"
- "Show the Realtor.com median list price for 23901 over the last 12 months as a table."

## Commands

| Command | What it does |
|---|---|
| `python -m fmv refresh [--only redfin]` | Pull sources, index, detect changes, send webhook alert |
| `python -m fmv brief` | Write `data/briefings/briefing-YYYY-MM-DD.md` |
| `python -m fmv daily` | refresh + brief + alert (for scheduling) |
| `python -m fmv ask "..."` / `chat` | The agent |
| `python -m fmv search "..."` | Raw vector search, no LLM needed |
| `python -m fmv status` | Metric catalog and recent change log |

## Swapping models and databases (`config.yaml`)

- **LLM:** `anthropic` (default `claude-sonnet-5-5`), `openai`, or `ollama` (local and free; set `model: llama3.1`). Any OpenAI-compatible server works through `base_url` (vLLM, LM Studio, Groq, Together).
- **Embeddings:** `sentence-transformers` (local, default), `openai`, `voyage`, `ollama`, or `hash` (zero dependencies, for testing).
- **Vector DB:** `chroma` (persistent, default) or `local` (numpy file store). Both sit behind one interface in `fmv/store.py`, so adding pgvector, Qdrant or Pinecone means writing one class.

## Keeping it updated automatically

- **GitHub Actions:** push this folder to a repo and add secrets `ANTHROPIC_API_KEY` (and optionally `HASDATA_API_KEY`). `.github/workflows/daily-refresh.yml` runs weekday mornings and attaches the briefing as an artifact.
- **cron:** `17 6 * * 1-5 cd /path/farmville-agent && .venv/bin/python -m fmv daily`
- **Alerts:** set `alerts.webhook_url` to a Slack, Teams or Discord webhook. Metrics moving more than `pct_change_threshold` (or half that in points for rates) and changed watched pages get pushed.

## Notes on the data

- Farmville is a thin market (about 15-25 closings a month). The agent is told to flag noise and not over-read single-month moves.
- Sources measure different things. Closed-sale DOM (Redfin: 24 days, Sep 2026) is not the same as active-listing DOM (Realtor.com/Movoto: 60-100 days), and median is not average. The agent explains these gaps instead of blending numbers.
- Respect each site's terms of use. Realtor.com and Redfin pages are fetched once per run. The structured research CSVs are the sanctioned bulk route.
