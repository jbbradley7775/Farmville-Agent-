# Change log

Everything the owner has asked for on the Farmville agent, newest first, from the first build to today. Each entry says what was
asked, what changed, and where it lives (a commit, a pull request, a branch, or somewhere outside the repo).

Sources for this log: the repo's git history; the Claude sessions that worked on this project (the build session of Nov 3, the
Nov 9 to 19 coursework session, and this session); and the "Farmville Agent Change Log" document in the Claude feed (Nov 19),
which is folded in below. Times are US Eastern unless marked UTC.

**Where to find things**
- `main`: the live version. Pull request #1 (Dec 8) brought in everything from Nov 30 and Dec 1.
- `stack-diagram-v3`: the Dec 9 diagram and change-log updates. Merged on Dec 9 by pull request #2 (merge commit `b227690`).
- `claude/busy-gauss-q5wh87`: the Nov 9 to 19 coursework session (W11 lab notebook and a PDF of the Nov 19 change log). Not merged.
  No agent code changed there.
- `claude/zen-shannon-7u0buh`: an unrelated sports picks agent that was moved to its own repository. Not part of this system.

---

## 2026-12-11
- **Asked (owner): make a Richmond, VA commercial and residential agent by duplicating this system, using Richmond BizSense, the
    Richmond Times-Dispatch and similar sources.** Built on the branch `richmond-agent` (based on `ollama-local`). Not merged and
    no pull request opened; the owner has not asked for one. No new GitHub repository was created, because this session may only
    work in this repo; the Richmond agent lives in its own folder, `markets/richmond/`, and can be split out later.
  - Same code, new market: `markets/richmond/config.yaml`, `prompts/system_prompt.md`, `seed/`, `imports/listings/`, `README.md`.
    Run with `FMV_CONFIG=markets/richmond/config.yaml python -m fmv daily`. Data goes to `markets/richmond/data/` (not committed).
  - Small code changes so one agent can cover several places (Farmville behaves exactly as before; its job list was checked):
    Realtor.com research at metro level and for a list of counties (read in one pass); Zillow home values at metro and county level;
    extra FRED series; names in briefings, the chat server and listings come from `market.short_name` and related settings; `.env`
    is also read from the folder you run in; the briefing snapshot takes the latest two points of each series for a many-place market.
  - Sources that work (checked 2026-12-11, robots.txt allows): Richmond BizSense feed; City of Richmond planning commission, planning
    news, economic development and press pages; Henrico planning and news pages; Chesterfield news. Data: Zillow and Realtor.com for the
    metro and for Richmond city, Henrico, Chesterfield and Hanover; FRED 30-yr and 15-yr mortgage rates and the FHFA house price index for the metro.
  - **Real run (in a scratch copy, hash embeddings, no model key):** 17 new documents, 6,117 metric points, 0 source errors, 435 vector
    chunks; the briefing came out as the raw summary (no model key) with all four jurisdictions; search and the metric tool returned
    Richmond data. Not yet run: a model-written briefing and the chat (no key here), and the GitHub Action (it cannot be started
    until the workflow is on `main`).
  - Later on 2026-12-11 (owner: add more Richmond real estate news sites): checked about 30 more addresses and added the ones whose
    robots.txt allows automated readers: Henrico news feed, Virginia Mercury, Cardinal News, WRIC, WTVR, NBC12 (feeds), Hanover
    news, Henrico Citizen front page and PlanRVA (pages). Test refresh: 147 new documents from the feeds, 0 source errors. No feed
    was found for Richmond Free Press (404), Richmond Magazine, Henrico Citizen or Chesterfield Observer (site unreachable), and
    Virginia Business's robots.txt disallows it, so those are left out.
  - **Not covered, on purpose:** the Richmond Times-Dispatch (richmond.com answers automated requests with HTTP 429; project rule 6 says
    never get around a block), Redfin and Realtor.com pages, the Greater Richmond Partnership site (blocked), CoStar, LoopNet, Crexi
    (rule 6). Google News feeds are not used for Richmond because Google's robots.txt disallows them (the Farmville agent still uses them).
  - Added `.github/workflows/richmond-daily.yml` (weekdays about 6:47 AM Eastern, separate cache and briefing artifact).
  - Added open decisions 13 and 14 below. Nothing was built for them.

## 2026-12-10
- **Decision (owner): run a free local model with Ollama on the owner's computer** (open decision 6, option b). The owner first
  supplied an Ollama cloud key. It is valid, but the account has no usage credits: every answer request returned "402: Add usage
  credits or subscribe", so it was not used, never stored in the repo or in GitHub, and the temporary copy in the test session was
  deleted. It was pasted into a chat, so it should be deleted or replaced on ollama.com. *Where: this entry.*
- **Added so a local model works well:**
  - `FMV_LLM_PROVIDER`, `FMV_LLM_MODEL`, `FMV_LLM_BASE_URL` and `FMV_LLM_TIMEOUT` in `.env` switch the model without editing
    `config.yaml`; a local model gets a 10-minute timeout.
  - Plain messages when the model server is not running or the model is not downloaded, in the chat, `ask` and `chat`.
  - If the model call fails for any reason, the briefing falls back to the raw-data summary and shows the reason, instead of failing.
  - `metric_history` relaxes a geo or source filter that matches nothing (a model wrote "Farmville, Virginia" for "Farmville, VA") and
    says so; when nothing matches it lists the series that exist. Tools ignore arguments they do not take, and an unknown tool name
    gets a clear error.
  - Docker compose can reach Ollama running on the host. A README section explains the setup.
- **Tested with a real local server** (Ollama 0.40.21, 4 CPU cores, no graphics card), through the agent's real tools:
  - `llama3.1` (8B): the September 2026 median sale price question was correct with its source (56 s); a map question (vacant B3
    parcels over 10 acres) was correct (31 s); the chat endpoint that OpenWebUI uses answered a count correctly (61 s). **When the data
    had nothing (average rent), it invented a figure and a source.** In an earlier run without the starter data it also invented a
    sale price.
  - `qwen3:8b`: over 10 minutes per question, too slow on that computer. `gpt-oss:20b` did not fit in memory, so it is untested.
  - A faster computer (Apple Silicon or a graphics card) will be much quicker; accuracy was not tested on one.
  *Where: branch `ollama-local`.*

## 2026-12-09
- **Decision (owner): keep the Anthropic key out for now.** Without it, the Action's briefing stays the raw-data version, there is
  no model behind `python -m fmv chat`, `ask` or the OpenWebUI chat window (a local model through Ollama would be the alternative, open
  decision 6), and the AI reading of Redfin and Realtor.com page numbers stays off (those pages are blocked on GitHub anyway). The
  weekday briefing written by a Claude session in the feed does not need the key. *Where: this change log and the README status.*
- **Asked: fix the Realtor.com, FRED and PDF source bugs** (the three that failed in the Dec 8 Action run for code or timeout
  reasons). Root causes and fixes:
  - **Realtor.com research files.** The code read the download through a text wrapper that hit "I/O operation on closed file" at the
    end of the file and discarded every row. It now reads in chunks. Tested on the live files: county 1,125 data points and ZIP
    23901 1,125 data points, 2016-07 to 2026-11. The ZIP file is 852 MB and is downloaded on every run; skipping it when unchanged
    would be a worthwhile follow-up.
  - **FRED mortgage rate.** Not a slow server and not fixable by retries: FRED stalls requests whose user agent has no contact
    address (tested: the same request with one answers at once). The request now identifies the project with a contact URL (new
    `http.contact_url` setting, used only for FRED), waits up to 60 seconds and tries up to 3 times. Tested: 104 weekly points, latest
    2026-12-03 at 7.21%.
  - **Town PDF.** pypdf 7 added a safety limit on content-stream size, and the Existing Land Use Map page exceeds it. One bad page can
    no longer fail a whole PDF, and a page that hits the limit is retried once with 5 times the limit (4 seconds for this map, 301
    characters of text). Works on pypdf 7.3.1 (what the Action installs) and on 6.17.0.
  - **Retries.** All sources now retry once on timeouts, dropped connections and 502, 503 or 504 answers, never on 4xx (blocks).
  - **Confirmed on GitHub** (Action run 48201137121 after the merge, 4 minutes 19 seconds): the Realtor.com files gave 1,125 points
    each (ZIP and county), FRED gave 104, and the Existing Land Use Map was read. Source errors fell from 7 to 3: Census (needs a
    key) and the blocked Redfin and Realtor.com pages. The briefing now includes the Realtor.com research figures and the mortgage
    rate (7.21% for Dec 3).
  *Where: pull request #7.*
- **Asked: tweak the Read Me and the GitHub README using three questions** (why it is needed, how the solution is designed, how the
  project is organized). The owner's Read Me draft (the plain-language overview) was used as the base. The GitHub `README.md` now
  opens with: (1) why the project exists (the problem, who has it, what is wrong with how they handle it now, from the customer
  discovery interviews); (2) the stack diagram embedded, a walk through the model, harness, tools and data, and a table of why each
  piece was chosen over the obvious alternative (noting where a choice was not tested against the alternative); (3) a table with one
  row for every top-level file and folder. A Trust and limits section and a dated Status section follow, and the existing reference
  sections (sources, GIS, setup, commands) sit below. Changes made to the draft's wording: the personalization idea is described as
  planned (the User Database is not built; open decision 5), "timely and accurate advice giver" became "answers with a source and a
  date" (the agent is not advice), "which you don't have" and "your prompt" were reworded, and the stale "on a branch, not yet
  merged" status was replaced with the current one. *Where: branch `readme-rewrite`.*
- **Asked: stop using the earlier version of the diagram.** The owner deleted the first sketch (`docs/stack-diagram-original.png`) on
  Dec 8. The lines in `CLAUDE.md`, the README and this log that still pointed to it were corrected (pull request #4). The owner
  then asked for the earlier redraw (`docs/stack-diagram-v2-redraw.svg`) to be deleted too, so `docs/stack-diagram.png` (version 3)
  is now the only diagram in the repo. Earlier versions remain in the git history. *Where: pull requests #4 and #5.*
- **Asked: upload the customer discovery PDF and create a customer discovery section.** The owner's notes from six interviews with
  CRE professionals (`Customer_Discovery.pdf`) are now in `docs/customer-discovery/`, with a page that turns them into six themes, a
  table of how the agent lines up (what it does today and the gaps), the owner's ideas from the notes, and what is next. The README
  has a short Customer discovery section that links to it. The page uses roles, not names; the PDF names the people interviewed and
  their employers, so it should be anonymized before the repository is made public. Open decision 11 was added for the ideas.
  *Where: branch `customer-discovery`.*
- **Asked: use the new diagram as the stack diagram.** The owner's version 3 is now the project's stack diagram:
  `docs/stack-diagram.png` (cropped from the owner's screenshot). The first sketch was removed by the owner on Dec 8 (commit
  `98bc90f`) and is no longer used. The earlier redraw, `docs/stack-diagram-v2-redraw.svg`, was deleted later the same day.
  `CLAUDE.md` and the README point to the new file.
  - The two red boxes (LLM and LLM Calls Tools) mark a design difference, per the owner, not unfinished work.
  - **Matches the build:** chat through OpenWebUI, the user query, the system prompt with tool instructions, the LLM calling tools,
    a scheduled checker calling Redfin, Zillow and Realtor.com, local news (Farmville Herald, Chamber of Commerce), results appended
    to one database that the LLM reads through an "Accesses the DB" step. CoStar, LoopNet and Crexi stay out.
  - **Not built yet:** a **User Database** with an "Append user history to User DB" step next to the chat interface; and **Web
    Scrapers** for the news sources including NewsBreak, with an "Append Results to DB" step. The build reads news through feeds and
    page fetches, and NewsBreak's headlines only appear after JavaScript runs, so it would need a browser-based scraper.
  - **Differs in shape:** the diagram shows one "GIS Vector Database" as the single store. The build keeps three: a vector store
    (parcel descriptions, pages, news), a numbers database (SQLite) and GIS layer files (GeoJSON). The Parquet label from the
    previous draft is gone. Not drawn: the numbers database, hand-collected listings, Census, FRED and the weekday briefing.
  - **Open decisions touched by the diagram** (none is marked decided; the owner has deferred them): #5, a User Database is drawn,
    so some per-user storage is intended, but what it holds and whether users can see or clear it is open. #9, NewsBreak is kept
    behind web scrapers, which points to option (b); the method is not chosen. #8, Parquet is no longer drawn; confirm it can be
    dropped. *Where: commit `117f34e`, pull request #2.*
- **Asked: pull together everything the owner has asked for, from the initial creation, as the change log.** This file is that
  rewrite. It merges the Nov 19 change log from the feed, the build session's history and this session's work, and adds a "Still
  open" list. *Where: commit `fac3a83`, pull request #2.*

## 2026-12-08
- **Asked: use the Hampden-Sydney presentation recording to edit the agent.** The 13-minute recording was transcribed on the build
  machine (the transcript is not stored in the repo). It matches the build on chat through OpenWebUI, a system prompt and tool loop,
  scheduled data pulls, a scheduled news search, a GIS tool (acreage, zoning, vacancy) and residential plus commercial coverage. It
  describes things not built yet: a database of users and their past queries, a locally hosted model as the default, and reuse in
  other towns. Positioning stated for the deck: outward-facing users, low cost, open to everyone, each user's queries personal and
  not fed into a shared system. The $300 a month price for the paid platform and the claim that its data is outdated are the team's
  statements: check and cite them before they go on a slide. In the Q&A the audience said these are design choices the team should
  make, not leave to an AI, so they are logged under Open decisions with options and nothing was built for them. An Audience section
  was added to `prompts/system_prompt.md` (outward-facing, not an internal sales tool, each user's questions private).
  *Where: commit `4bbee7b`.*
- **Asked: leave the open decisions for later.** Noted at the top of Open decisions. *Where: commit `5e7d83b`.*
- **Asked: update the GitHub agent, then "open the pull request and merge it".** Pull request #1 (`gis-vectorize`) was merged into
  `main`. It carried the Town GIS work, the chat server, the Chamber pages, the listings import, the weekday briefing logic, the
  system prompt, `CLAUDE.md`, the first change log and the version 2 diagram. *Where: pull request #1, merge commit `c4f50b9`.*
- **Asked: run the Action now.** Run 48191920875 passed in about 7.5 minutes. The map data downloaded and was indexed on GitHub
  (3,119 records; the vector store holds 4,159 pieces). Seven sources failed without failing the run:
  - Redfin page (HTTP 405) and Realtor.com page (HTTP 429): blocked on GitHub's machines. Expected.
  - Realtor.com research files, zip and county: a bug in `_stream_csv`. The whole file is read, then "I/O operation on closed file"
    throws the data away. Reproduced locally. Fixed Dec 9.
  - Census: the API now requires a free key and `CENSUS_API_KEY` is not set.
  - FRED mortgage rate: timed out on the runner (the same request works from elsewhere). Fixed Dec 9; the cause was not retries.
  - Existing Land Use Map PDF: the PDF reader's safety limit. Fixed Dec 9.

  Also noticed, not investigated: Zillow's value for 2026-09 changed from $273,134 (Nov 5 pull) to $264,431 (Dec 9 pull). The
  database overwrites old values and keeps no history of revisions. And all 23 Action briefings from Nov 5 to Dec 9 say "No LLM key
  configured", so the Anthropic key is not reaching the Action. *Where: GitHub Actions run; no code change.*

## 2026-12-02 and 2026-12-03 (no repo changes)
- **Asked: what the system is looking to do, which tools it uses, what is left to finish it from the owner's revised diagram, and
  whether it meets the pitch guidelines.** Answered in chat. The owner clarified that red in the diagram means "a difference in
  design", not "incomplete". The to-do list from that review became open decisions 8 to 10.
- **Asked: explain the harness, and show it on one slide.** A one-slide PowerPoint and a "Harness in One Slide" deck were made in
  the feed. *Where: feed only.*

## 2026-12-01
- **Asked: edit the owner's system prompt draft to fit anything missed.** The owner's draft chose a simple retrieval approach for the
  chat and a modular, agent-style approach for the scheduled data pull, and set a role, task, output, a request to explain reasoning
  step by step and log it, and four rules (knowledge folders, session-start crawl, a tools folder, stop and ask on design decisions).
  It was rewritten into `prompts/system_prompt.md` (what the running agent sees) and `CLAUDE.md` (rules for the AI that builds the
  project). The chat and builder rules were separated, the retrieval description was corrected, paid sources were removed and
  safety rules were added. The step-by-step reasoning log was changed to a short "how I got this" in answers, with change-log
  entries only for decisions that change the system. Revert if you want the full log. *Where: commit `bec0657` (via pull request #1).*
- **Asked: refresh data and write briefings every weekday.** Options were weekly only, keep Monday and Friday briefings, or daily
  data with a weekly briefing. The owner chose daily data and a daily briefing. The GitHub Action already ran every weekday; the
  Claude scheduled briefing task moved from Monday and Friday to every weekday at 7:47 AM Eastern. Each briefing now covers the time
  since the previous one (Monday covers the weekend) instead of a fixed 7 days. *Where: `bec0657`; the scheduled task is outside the repo.*
- **Asked: change the diagram.** CoStar, LoopNet and Crexi were removed (no subscription, and they block automated readers) and
  replaced by hand-collected listings. The Chamber of Commerce, Town GIS, a numbers store next to the vector store and the weekday
  briefing were added. Saved as `docs/stack-diagram.svg` (deleted Dec 9; see below). *Where: `bec0657`.*
- **Created: this change log** (first version) and the "Open decisions" list.

## 2026-11-30
- **Asked: is the GIS data vectorized, how could it be, and "vectorize both".** Built: the town's ArcGIS layers are downloaded as
  GeoJSON, a description of every parcel (about 3,100) and zone and district summaries are embedded for search, and a `gis_query`
  tool answers exact questions (acreage, zoning, vacant or built, district, owner, distance, nearest water and sewer main). Only the
  town's own ArcGIS service is used (the app also links Louisa County's map, which had skewed feature counts). Two mis-georeferenced
  district layers are re-projected and kept only if they land inside the town. Descriptions were reworded to lead with size, use and
  zoning after a test showed search by meaning cannot tell "large" from "small", so size questions go to `gis_query`.
  *Where: commits `64225cb`, `6fbff28` (pull request #1).*
- **Asked: mark up the diagram page and fill in the gaps, given no CoStar, LoopNet or Crexi subscriptions.** Added: a chat server
  for OpenWebUI (`python -m fmv serve`, with a Dockerfile and compose file, not yet run end to end), the Farmville Area Chamber of
  Commerce news and events pages, and a hand-collected listings import (`imports/listings/*.csv`). *Where: commit `16fa719`
  (pull request #1). The "Farmville Agent Status Map" and "Farmville Stack Diagram" pages are in the feed.*
- **Asked: build on the Rivet cluster `huge-grinder`. Not carried out.** The Rivet connector could not be attached to the session
  and no application was chosen, so nothing was built or deployed. No Rivet credentials were stored.

## 2026-11-19 (separate session; branch `claude/busy-gauss-q5wh87`; nothing merged)
This is the "Farmville Agent Change Log" document from the feed, folded in. It covers decisions made after the first commit, all in
one Claude Code session between Nov 9 and Nov 19: one commit for the worksheet (`4fb8632`), one for the PDF of the log (`a6c77bd`),
no pull request, and no change to the agent code in `fmv/`.
- **Change log and blueprint.** The change log was turned into a document (requested). A "Farmville Agent Blueprint" page was
  published from the "Building effective agents" article. Its design proposals, none built:
  - write 20 test questions with known answers first, then add one change at a time;
  - tools: fixed lists of allowed values, clearer boundaries between tools, `list_metrics` merged into `metric_history`,
    `compare_sources` and `calculate` added, and `refresh_data` moved out of chat;
  - the chat stays one agent with a 10-step cap (a cheap router only if tests show savings);
  - the refresh becomes a workflow with parallel fetching, code checks between steps and a second model that checks the briefing;
  - left out: a lead agent with helpers, specialist agents and voting (about 8 tools and one market, so extra cost for no
    measurable gain).
- **Article reading.** The agent was classified as: chat is an agent, refresh is a workflow. A helper agent read the article so the
  answer came from the page.

## 2026-11-12
- **Asked: break down the system using Anthropic's "Building effective agents" and say what to add.** Answered in chat, and the
  "Farmville Agent Map" page was published in the feed (later updated to say weekday briefings). *Where: feed only.*

## 2026-11-10
- **Asked: log in to the owner's ArcGIS account to create area maps.** Not carried out: the session cannot sign in for the owner,
  the owner declined the secure key form, and the owner dropped the request.
- **Asked: can the agent be fine-tuned with guidelines, and does it update on GitHub?** Answered in chat (the instructions live in
  the code and config; a plain-English guidelines file was suggested). Not built then; it became `prompts/system_prompt.md` on Dec 1.
- **Asked: a scheduled task for a briefing twice a week (Monday and Friday) into the Claude feed.** Created as a Claude scheduled
  task at 7:47 AM Eastern. It moved to every weekday on Dec 1. *Where: outside the repo.*

## 2026-11-09 (separate session; branch `claude/busy-gauss-q5wh87`)
- **Worksheet.** A Week 11 lab worksheet was completed with the agent's data and saved as `coursework/W11_Lab.ipynb`. Decisions
  recorded in the feed log:
  - Part 1: used the agent's own `seed/` data and `config.yaml` sources (requested); described each source's terms without
    claiming one license; said the data is in hand with the Realtor.com files as the fallback; did not open
    `.github/workflows/ANTHROPIC_API_KEY` because the permission system blocked the read.
  - Part 2: the loader tries a local copy, then a clone with `GITHUB_TOKEN` from Colab Secrets, then a zip upload; documents load as
    a list and metrics as a table, with a check cell that splits text like `fmv/store.py`; the cells were run with a small script,
    so the saved outputs are not from Colab; the worksheet says Claude Code wrote the loader, not BoodleBox.
  - Part 3: listed the 7 existing tools plus 7 unbuilt ideas; ruled out a plain pipeline, multiple or hierarchical agents and a
    knowledge graph; chose a single-agent router plus one corrective behavior, which matches what `fmv/agent.py` already does.
  - A repo zip with a `Farmville-Agent-/` folder at the top was made for the notebook, leaving out the API-key file and `.env`.
  *Where: commit `4fb8632`; no pull request.*

## 2026-11-05
- **Asked: where to upload the agent, how to upload the zip to GitHub from an iPad, and "add the zip to my GitHub".** The owner
  created the private repository `jbbradley7775/Farmville-Agent-` (13:56). The build session could not use its own GitHub token, so
  it attached the new repo, cloned it (empty) and pushed the code as the first commit. *Where: commit `f5ab276`, 13:57, branch `main`.*
- **Owner's own change:** `.github/workflows/ANTHROPIC_API_KEY`, a text file of setup instructions for the API key (14:29). It holds
  no key (checked Dec 8). *Where: commit `a36cff5`.*
- **Asked: what is going on in the market on 11/01/2026.** Answered from the seed data and a web search. No change.
- **Asked: how to add the Anthropic key to the GitHub Action.** Instructions given; the owner reported adding the secret. The
  Action's briefings still say "No LLM key configured" (see Still open). Also asked: what is in the briefing zip. Explained.

## 2026-11-03
- **Initial creation, in a separate Claude session ("Farmville VA market agent").** A retrieval agent for the Farmville, Virginia
  real-estate market (Town of Farmville, ZIP 23901, Prince Edward County). Sources feed a vector store and a numbers database
  (SQLite time series); changes are detected and flagged; an LLM agent with tools answers questions; briefings and alerts are
  written. Built:
  - sources: Town of Farmville pages and zoning PDFs, the town's ArcGIS map layer counts, the Redfin and Realtor.com market pages,
    Realtor.com research files, Zillow home values, the FRED mortgage rate, Census data, the Farmville Herald and Google News feeds,
    with optional HasData for blocked pages;
  - the `fmv` package: sources, store, embeddings, LLM layer (Claude, OpenAI or a local Ollama model), agent, pipeline, CLI;
  - `config.yaml`, `requirements.txt`, `.env.example`, a README, and starter data in `seed/` pulled on 2026-11-03;
  - a GitHub Action that refreshes every weekday at 6:17 AM Eastern and attaches the briefing;
  - a zip of the code delivered to the owner, and a market snapshot note. Pushed to GitHub on Nov 5 (above).

---

## Still open
1. **The Anthropic key is left out for now (owner's decision, Dec 9).** The secret added on Nov 5 was never picked up: all 23 Action
   briefings from Nov 5 to Dec 9 say "No LLM key configured". If it is added later, check it is a repository secret named exactly
   `ANTHROPIC_API_KEY`. See open decision 6 for the language model.
2. **`.github/workflows/ANTHROPIC_API_KEY`.** The Nov 19 log warned it might hold a real key. It holds only two lines of setup text, so
   there is nothing to revoke. Deleting the file is optional.
3. **Census key.** Census needs a free key (`CENSUS_API_KEY`). The Realtor.com files, FRED and PDF fixes are in and were confirmed on
   GitHub on Dec 9.
4. **Coursework items** from the Nov 19 log: confirm the "Claude Code, not BoodleBox" wording in Part 2 of the W11 worksheet; decide
   whether to build the blueprint in the repo, starting with the tool descriptions.
5. **Five more customer discovery interviews**, per the owner's notes, ideally including people in Farmville and Prince Edward County.
6. **Open decisions**, below.

## Open decisions (waiting for the owner)
_Deferred by the owner on 2026-12-08: these will be decided at a later date. Nothing is built for them until they are answered._

1. **`knowledge/` folder.** Options: (a) generate the summary files from the database every run, so they never go stale (recommended);
   (b) write and maintain them by hand. Rules 1 and 2 in CLAUDE.md wait on this.
2. **`tools/` folder.** Options: (a) leave the tools in `fmv/` and add `tools/` as an index with a README (recommended);
   (b) move every tool into `tools/`, which touches working code.
3. **Users adding leads or tips** (a site someone has seen that is on no listing site). Options: (a) none: the agent only reads public
   data (simplest, recommended to start); (b) a form or chat command that saves a lead for that user only; (c) a shared lead pool
   everyone can see. Effort and risk rise from a to c.
4. **Whose data is whose.** Options: (a) each user's questions and leads stay private to them (matches the presentation; recommended);
   (b) pool anonymous usage to improve the agent, such as which questions are common; (c) pool leads across users, which needs rules
   on credit and visibility.
5. **A memory of each user** (the areas and property types they follow, to personalize answers). Options: (a) none: OpenWebUI already
   keeps each user's chat history; (b) a small profile the user can see and clear (recommended if you want personalization);
   (c) the agent learns silently from history (privacy risk, not recommended). Where it is stored is part of the decision.
6. **The language model.** *Decided Dec 10 (owner): option (b), a free local model through Ollama.* The presentation hoped for a locally hosted model to keep costs low. Options: (a) the Anthropic API (works
   today; about $1 to $3 a month by an unmeasured estimate); (b) a free local model through Ollama (no usage cost, but the computer
   must stay on, it is weaker at using tools, and it is untested here); (c) both: local for chat, Claude for briefings.
7. **More than Farmville.** The idea of carrying the system to other towns. Options: (a) stay Farmville-only for now (recommended);
   (b) make the town a setting in `config.yaml` (name, ZIP, county, GIS service, news feeds) so a second town is a copy of one file;
   (c) find each town's GIS service automatically (large and uncertain).
8. **Parquet's role.** Options: (a) alongside the GeoJSON files (recommended); (b) replace them; (c) the only home of the GIS vectors.
9. **NewsBreak.** Options: (a) drop it, since Google News covers the same stories (recommended); (b) read it with a browser or paid
   scraper.
10. **Memory between scheduled runs.** The weekday briefing session starts empty each time. Options: (a) the GitHub Action saves a
    data snapshot on a separate branch and the session loads it (recommended); (b) leave as is; (c) drop the session and use the
    Action with an API key.
11. **Ideas from customer discovery** (decades of maps and growth analysis, a development map, building age and maintenance).
    Options: (a) keep them as ideas until the five more interviews are done (recommended); (b) prototype the development map from
    the Town GIS layers already loaded (parcels, zoning, vacancy, utilities, districts), the closest to what exists; (c) go for the
    multi-market versions, which depend on open decision 7 and on data not yet collected.
12. **Invented numbers from small local models.** In testing, `llama3.1` made up a rent figure and a source when the data had nothing.
    Options: (a) a check that compares the dollar figures in each answer with the figures the lookups returned and adds a visible
    warning when one is missing (recommended; it never blocks an answer, and a rounded figure such as "$275K" would pass); (b) use a
    stronger model, such as Claude, for anything where trust matters; (c) accept it and rely on the prompt's "never invent numbers" rule.
13. **Richmond Times-Dispatch coverage.** The site blocks automated readers (HTTP 429). Options: (a) leave it out and add stories by hand:
    paste them into a chat or the listings folder; no effort, nothing automated, no risk (recommended for now); (b) ask the Times-Dispatch
    for a feed or a data license, or use their paid digital subscription's email alerts forwarded to the agent; effort and cost depend on
    them; (c) use the paid HasData Google News search the system already supports, headlines only; small cost and a monthly fee, and it
    reads Google's results rather than their site.
14. **Richmond maps and parcels.** The agent has no parcel or zoning layers for Richmond, so the `gis_query` tool is empty there. Options:
    (a) find the City of Richmond, Henrico and Chesterfield open-data parcel layers and build the same kind of parcel search; a few days
    of work and the data must be checked first (recommended once the owner picks which jurisdiction matters most); (b) start with the
    City of Richmond only; about a day or two, and it covers the least ground; (c) skip maps and rely on news, market data and listings.
