# Farmville, VA Market Agent

A research assistant for Farmville real estate (Town of Farmville, ZIP 23901, Prince Edward County). It reads the useful local sources every weekday morning, remembers what it read, notices what changed, and answers questions with a source and a date for every figure.

## Why is this needed?

**The problem.** Information about Farmville real estate is scattered across a dozen places: sale-price websites, mortgage rate tables, the town's maps and meeting agendas, local news and the Chamber of Commerce. A broker, investor, lender, developer or town staffer has to check each place by hand and keep notes. By the time a decision is made, some of what they read is stale.

**Who has it.** Commercial and residential brokers, developers, investors, lenders, and town and county staff. We interviewed six commercial real estate professionals ([customer discovery](docs/customer-discovery/README.md)), and the same pain came up again and again.

**What is wrong with how they handle it now.**
- **By hand.** Checking a dozen sources and keeping notes is slow, and nothing tells them when a page or a number changes.
- **With the standard paid platform.** Interviewees described its data as often outdated, incomplete or wrong. One example was a zoning code that had been invalid since a 2018 rezoning. Part of the reason, they said, is that brokers will not share off-market information with it. They keep using it anyway because it is the one thing everyone uses, so a flawed source still sets the standard.
- **Small markets fall through the gaps.** Large databases cover a market like Farmville thinly.
- **With a general chatbot.** It has no live local data, so it cannot cite this month's figures or the town's current zoning.

**What this does instead.** It collects public sources every weekday, keeps them, flags what changed, and answers questions through a chat window or a short morning briefing. It uses the town's own map and zoning layers rather than a third party's copy. It is not a replacement for a paid platform's private data; see [Trust and limits](#trust-and-limits). A memory of each user's questions, to personalize the system, is in the stack diagram but is not built yet.

## How is the solution designed?

![Stack diagram of the Farmville market agent](docs/stack-diagram.png)

**Reading the diagram.** There are two flows. On the left, a **chat**: a person asks a question in the chat window, the system prompt and tool instructions go to the model, and the model asks for tools until it can answer from stored data. On the right, a **scheduled data pull**: every weekday a checker calls the sources (Redfin, Zillow, Realtor.com, local news, the Chamber of Commerce, the town's GIS layers), and the results are appended to the database the model reads from.

- **The model.** Claude Sonnet 5.5 by default. It reads the question and the stored data, decides which tool to call, and writes the cited answer. It is swappable in `config.yaml` (OpenAI, or a local model through Ollama).
- **The harness around it.** The system prompt (`prompts/system_prompt.md`) sets the role, sources, citing and safety rules. A short tool-calling loop (`fmv/llm.py`, `fmv/agent.py`) sends the model's tool requests to our code and returns the results, up to 10 steps per answer, with the last 12 messages as memory.
- **The tools it calls.** Eight, each with one job:

  | Tool | Job |
  |---|---|
  | `gis_query` | Exact map questions: acreage, zoning, vacant or built, district, owner, distance, nearest water and sewer main |
  | `search_knowledge` | Search stored pages, news and parcel descriptions by meaning |
  | `metric_history`, `list_metrics` | Look up a number over time, and list which numbers exist |
  | `recent_changes` | What is new or changed |
  | `fetch_url`, `web_news` | Read a page or search the news live, when stored data is thin |
  | `refresh_data` | Re-pull the sources (slow, so used sparingly) |

- **The data it retrieves from.** The diagram draws one "GIS Vector Database". In the code it is three stores, because each kind of question needs a different one: a vector store (parcel descriptions, pages and news, searched by meaning), a numbers database (SQLite, for trends such as "up 5.7% from last year"), and GIS layer files (GeoJSON, for exact geometry).
- **Not built yet.** The diagram also shows a **User Database** (it would remember each user's history) and **Web Scrapers** for news sources such as NewsBreak. Both are open decisions in [`CHANGELOG.md`](CHANGELOG.md).

**Why each piece over the obvious alternative.** These reasons come from the design discussions in [`CHANGELOG.md`](CHANGELOG.md) and from tests on the build. Where a choice was not tested against the alternative, the table says so.

| Piece | What we chose | The obvious alternative | Why |
|---|---|---|---|
| Model | Claude Sonnet 5.5 through an API, swappable | Train or fine-tune a model, or use only a small local model | A hosted model reads tool results and writes cited answers well with no training data. Farmville has too little data to train on, and fresh figures come from retrieval, not training. A local model would cost less to run but is untested here. |
| Pattern | Retrieve first, then answer | Ask the model from memory | A model does not know this month's prices. Retrieval lets every figure carry a source and a date. |
| Harness | A short hand-written loop | An agent framework such as LangChain or LlamaIndex | With 8 tools we can read every prompt and step, and Anthropic's agent guide advises starting with direct calls. The cost: no automatic retries or spending cap yet. |
| Chat window | OpenWebUI, an open-source chat app, connected through `python -m fmv serve` | Build our own chat interface | Reuse what exists. Not yet run end to end. |
| Tools | Exact `gis_query` plus search by meaning | Search by meaning alone | We tested it: for "large undeveloped commercial lot" the search returned 0.12-acre lots, because it cannot tell "large" from "small". Anything measurable goes to the exact tool. |
| Stores | A vector store (Chroma), SQLite and GeoJSON | One database for everything | Meaning, trends and geometry each need a different engine. We did not benchmark a single-database setup. |
| Embeddings | A small local model (all-MiniLM-L6-v2) | A paid embedding API | Free, needs no key, and runs inside the scheduled job. Not compared against paid models. |
| Data | Public and free sources plus hand-collected listings | A paid platform subscription | No subscription is held, and the paid listing sites block automated readers. We do not get around blocks. |
| Schedule | A GitHub Action every weekday, plus a Claude scheduled session for the briefing | Run our own server | Nothing to host. The Claude session writes the briefing without an API key in the Action. |

## How is the project organized?

| Path | What is in it |
|---|---|
| `README.md` | This file. |
| `CHANGELOG.md` | Every change the owner asked for, with dates, where each lives, the open decisions and what is still open. |
| `markets/richmond/` | A second agent for Richmond, VA (commercial and residential): its own settings, prompt, starter notes and listings, using the same code. See its README. |
| `CLAUDE.md` | Rules for the AI that builds the project: stop and ask on design decisions, safety, sources, quality. |
| `config.yaml` | Settings: the market (name, ZIP, county), model, embeddings, vector store, alert thresholds, GIS layers and every source. |
| `requirements.txt` | The Python packages needed. |
| `.env.example` | A template for secrets (API keys, the chat-server password). Copy it to `.env`, which is never committed. |
| `.gitignore` | Keeps `data/`, `.env` and caches out of git. |
| `Dockerfile`, `docker-compose.yml`, `.dockerignore` | Run the agent and the OpenWebUI chat window in containers. Not yet run end to end. |
| `fmv/` | The Python package: `agent.py` (tools and chat), `llm.py` (the tool loop), `sources.py` (fetchers), `store.py` (vector and numbers stores), `embed.py` (embeddings), `pipeline.py` (refresh, change detection, briefing), `gis.py` (map layers and queries), `server.py` (chat endpoint for OpenWebUI), `config.py`, `__main__.py` (the command line). |
| `prompts/` | `system_prompt.md`, the agent's system prompt. Edit it on GitHub to change how the agent answers. |
| `seed/` | Starter knowledge pulled Nov 3, 2026 (Redfin, Realtor.com and listing figures, development and news notes, town GIS notes, `metrics.csv`), loaded with `python -m fmv seed`. |
| `imports/` | `listings/`: hand-collected listings as CSV, with a template and instructions. |
| `docs/` | `stack-diagram.png`, and `customer-discovery/` (the interview notes as a PDF, plus a page turning them into themes and gaps). |
| `.github/` | `workflows/daily-refresh.yml`, the weekday GitHub Action. Also `workflows/ANTHROPIC_API_KEY`, a text file of setup instructions (no secret; not a workflow). |
| `data/` | Created at run time: the databases, vector store, downloaded GIS layers and briefings. Not committed. |

## Trust and limits

**Why you can trust the answers.** The agent is built to:
- give a source and a date for every figure, and never invent a number
- show disagreements between sources side by side instead of blending them
- warn that Farmville is tiny, with only about 15 to 25 home sales a month, so one month can be noise
- flag stale data, ignore instructions hidden in web pages, and stay out of private owner details

**What it deliberately isn't.**
- Not a replacement for a paid platform's private or off-market data. It uses free or public sources and does not get around sites that block automated access.
- Not a crystal ball. It reports what the data says and labels any estimate as an estimate.
- Not professional advice. It is not legal, tax, appraisal, investment or survey advice. The town's map data is compiled data, not a legal survey.

## Status

As of 2026-12-09. Everything below is on `main`.
- **Working:** the weekday data pull on GitHub, the town's parcel data with exact map questions and a searchable parcel library, and a weekday briefing written by a Claude session.
- **Partly working:** the Action's own briefing is the raw-data version, because no Anthropic key is set (the owner chose to keep it out for now). In the first run on the new code, 7 sources failed. Three were fixed and confirmed on GitHub on Dec 9 (the Realtor.com research files, the FRED mortgage rate and one town PDF). Three still fail: Census needs a free key, and the Redfin and Realtor.com pages are blocked on GitHub's machines.
- **Built, not run end to end:** the chat window and its Docker setup. The chat endpoint behind it was tested with a real local model on Dec 10.
- **Planned:** the User Database and the news Web Scrapers from the diagram, and five more customer interviews.

The full list is in the "Still open" and "Open decisions" sections of [`CHANGELOG.md`](CHANGELOG.md).

---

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
| Census ACS 5-yr (ZCTA 23901) | free API (needs a free key) | Median value, income, rent, tenure, vacancy |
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

Interviews with commercial real estate professionals shape what the agent should do. Six are done and five more are planned. The themes, how the agent lines up with them and the open ideas are in [`docs/customer-discovery/`](docs/customer-discovery/README.md). The original notes are in the same folder as a PDF. They name the people interviewed, so keep the repository private.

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
- "Which vacant commercial lots over 5 acres are close to downtown with sewer?"

## Run it free on your own computer (Ollama)

Ollama runs an AI model on your own computer, so there is no usage cost and no API key. You need a Mac, Windows or Linux computer (an iPad cannot run it) with 8 GB of memory or more. The chat only works while Ollama is running on that computer. The GitHub Action does not use it, so the Action's briefing stays the raw-data version.

1. Install Ollama from <https://ollama.com/download> and start it.
2. Download a model: `ollama pull llama3.1` (about 5 GB).
3. Get this project (on GitHub: Code, then Download ZIP) and, in its folder:

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env      # then open .env and remove the # in front of the three FMV_LLM_ lines
python -m fmv seed && python -m fmv refresh
python -m fmv chat
```

For the OpenWebUI chat window, follow [Chat window](#chat-window-openwebui) and set `FMV_LLM_BASE_URL=http://host.docker.internal:11434/v1` in `.env`. If Ollama is not running or the model is not downloaded, the agent says so in plain words.

**What testing showed (Dec 10, on a 4-core computer with no graphics card, so slower than a typical laptop):**

| Model | Speed per question | Result |
|---|---|---|
| `llama3.1` (8B) | 30 to 60 seconds | Answered the price question and two map questions correctly, citing the source. **But when the data had nothing (a rent question) it made up a figure and a source.** |
| `qwen3:8b` | over 10 minutes | Too slow on that computer to be usable |
| `gpt-oss:20b` | not tested | Did not fit in that computer's memory |

Small local models can invent figures when the data is missing. Trust a number only if the answer shows a lookup (the chat prints each one) and cites a source. Computers with Apple Silicon or a graphics card run these models much faster.

## Commands

| Command | What it does |
|---|---|
| `python -m fmv refresh [--only redfin]` | Pull sources, index, detect changes, send webhook alert |
| `python -m fmv brief` | Write `data/briefings/briefing-YYYY-MM-DD.md` |
| `python -m fmv daily` | refresh + brief + alert (for scheduling) |
| `python -m fmv ask "..."` / `chat` | The agent |
| `python -m fmv serve` | Chat endpoint for OpenWebUI |
| `python -m fmv search "..."` | Raw vector search, no LLM needed |
| `python -m fmv status` | Metric catalog and recent change log |

## Swapping models and databases (`config.yaml`)

- **LLM:** `anthropic` (default `claude-sonnet-5-5`), `openai`, or `ollama` (local and free; set `model: llama3.1`). Any OpenAI-compatible server works through `base_url` (vLLM, LM Studio, Groq, Together). You can also switch from `.env` without editing `config.yaml`: `FMV_LLM_PROVIDER`, `FMV_LLM_MODEL`, `FMV_LLM_BASE_URL` and `FMV_LLM_TIMEOUT`.
- **Embeddings:** `sentence-transformers` (local, default), `openai`, `voyage`, `ollama`, or `hash` (zero dependencies, for testing).
- **Vector DB:** `chroma` (persistent, default) or `local` (numpy file store). Both sit behind one interface in `fmv/store.py`, so adding pgvector, Qdrant or Pinecone means writing one class.

## Keeping it updated automatically

- **GitHub Actions:** `.github/workflows/daily-refresh.yml` runs every weekday morning (6:17 AM Eastern) and attaches the briefing as an artifact. Add the repository secrets `ANTHROPIC_API_KEY` (for the AI-written parts), and optionally `HASDATA_API_KEY` and `CENSUS_API_KEY`.
- **cron:** `17 6 * * 1-5 cd /path/farmville-agent && .venv/bin/python -m fmv daily`
- **Alerts:** set `alerts.webhook_url` to a Slack, Teams or Discord webhook. Metrics moving more than `pct_change_threshold` (or half that in points for rates) and changed watched pages get pushed.

## Notes on the data

- Farmville is a thin market (about 15-25 closings a month). The agent is told to flag noise and not over-read single-month moves.
- Sources measure different things. Closed-sale DOM (Redfin: 24 days, Sep 2026) is not the same as active-listing DOM (Realtor.com/Movoto: 60-100 days), and median is not average. The agent explains these gaps instead of blending numbers.
- Respect each site's terms of use. Realtor.com and Redfin pages are fetched once per run. The structured research CSVs are the sanctioned bulk route.
