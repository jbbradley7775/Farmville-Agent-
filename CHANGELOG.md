# Change log

Newest first. Each entry says what changed and why. Design decisions are listed with the options that were offered.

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
1. **`knowledge/` folder.** Options: (a) generate the summary files from the database every run, so they never go stale (recommended);
   (b) write and maintain them by hand. Rules 1 and 2 in CLAUDE.md wait on this.
2. **`tools/` folder.** Options: (a) leave the tools in `fmv/` and add `tools/` as an index with a README (recommended);
   (b) move every tool into `tools/`, which touches working code.

## 2026-11-30
- Town GIS: downloads 9 layers, indexes a description of every parcel, adds the `gis_query` tool for exact spatial questions.
  Kept only the town's own ArcGIS service (the app also links Louisa County). Repaired two mis-georeferenced district layers.
- Chat server for OpenWebUI (`python -m fmv serve`), Docker files (not yet run), Chamber of Commerce pages, and the
  `imports/listings/` CSV import for hand-collected listings.

## 2026-11-03
- First version: sources, vector store, metrics store, change detection, briefings, chat agent, daily GitHub Action.
