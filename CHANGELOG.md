# Change log

Newest first. Each entry says what changed and why. Design decisions are listed with the options that were offered.

## 2026-12-08
- Reviewed the recording of the Hampden-Sydney presentation (about 13 minutes, transcribed on the build machine; the transcript is
  not stored in the repo). What it says about the design, checked against the build:
  - **Matches the build:** chat through OpenWebUI; a system prompt and a tool-calling loop; scheduled data pulls from Redfin, Zillow
    and Realtor.com; a scheduled local-news search; a GIS database reached through a tool; tools for GIS queries (acreage, zoning,
    vacancy), live news and data refresh; residential and commercial.
  - **Does not match yet:** a database of users and their past queries that builds a profile of what each user works on; a locally
    hosted model as the default (the build defaults to Claude through an API; a local model is supported but untested); reuse in other
    towns (the sources and prompt are Farmville-only).
  - **Positioning stated, for the deck:** aimed at outward-facing users, not internal teams; low cost; open to everyone; each user's
    queries stay personal and are not fed into a shared system. The $300 a month price for the paid platform and the claim that its
    data is outdated are the team's statements: check and cite them before they go on a slide.
- Added an Audience section to `prompts/system_prompt.md` (outward-facing, not an internal sales tool, each user's questions private).
  No code changed.
- In the Q&A the audience was told that these questions are design choices the team should make, not leave to an AI. They are logged
  under Open decisions, with options. Nothing was built for them.

## 2026-12-01
- **Decision (owner): refresh data and write briefings every weekday.** Options were weekly only, keep Monday and Friday briefings, or
  daily data with a weekly briefing. The owner chose daily data and a daily briefing. The GitHub Action already ran every weekday;
  the Claude scheduled briefing task moved from Monday and Friday to every weekday at 7:47 AM Eastern. Each briefing now covers the
  time since the previous one (Monday covers the weekend) instead of a fixed 7 days.
- **Decision (owner): update the stack diagram.** CoStar, LoopNet and Crexi were removed (no subscription, they block automated
  readers) and replaced by hand-collected listings. Added the Chamber of Commerce, Town GIS, a metrics store next to the vector store,
  and the weekday briefing. Saved as `docs/stack-diagram.svg`; the original sketch is kept in `docs/stack-diagram-original.png`.
- Added `prompts/system_prompt.md` (the agent's system prompt, now editable on GitHub without code) and `CLAUDE.md` (rules for the
  AI that builds the project). The prompt was rewritten from the owner's draft: the chat and the builder rules were separated, the
  RAG description was corrected, paid sources were removed, and safety rules were added.
- Reasoning log: the draft asked for step-by-step reasoning appended to the change log for every answer. Changed to a short
  "how I got this" in answers, and change-log entries only for decisions that change the system. Revert if you want the full log.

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
6. **The language model.** The presentation hoped for a locally hosted model to keep costs low. Options: (a) the Anthropic API (works
   today; about $1 to $3 a month by an unmeasured estimate); (b) a free local model through Ollama (no usage cost, but the computer
   must stay on, it is weaker at using tools, and it is untested here); (c) both: local for chat, Claude for briefings.
7. **More than Farmville.** The idea of carrying the system to other towns. Options: (a) stay Farmville-only for now (recommended);
   (b) make the town a setting in `config.yaml` (name, ZIP, county, GIS service, news feeds) so a second town is a copy of one file;
   (c) find each town's GIS service automatically (large and uncertain).
8. **Parquet's role** (from the chat of Dec 2). Options: (a) alongside the GeoJSON files (recommended); (b) replace them; (c) the only
   home of the GIS vectors.
9. **NewsBreak** (Dec 2). Options: (a) drop it, since Google News covers the same stories (recommended); (b) read it with a browser or
   paid scraper.
10. **Memory between scheduled runs** (Dec 2). The weekday briefing session starts empty each time. Options: (a) the GitHub Action
    saves a data snapshot on a separate branch and the session loads it (recommended); (b) leave as is; (c) drop the session and use
    the Action with an API key.

## 2026-11-30
- Town GIS: downloads 9 layers, indexes a description of every parcel, adds the `gis_query` tool for exact spatial questions.
  Kept only the town's own ArcGIS service (the app also links Louisa County). Repaired two mis-georeferenced district layers.
- Chat server for OpenWebUI (`python -m fmv serve`), Docker files (not yet run), Chamber of Commerce pages, and the
  `imports/listings/` CSV import for hand-collected listings.

## 2026-11-03
- First version: sources, vector store, metrics store, change detection, briefings, chat agent, daily GitHub Action.
