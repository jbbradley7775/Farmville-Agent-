# Farmville CRE agent: rules for the AI that builds this project

Read this first. It is written for Claude Code and any other AI working in this repo.
The prompt the running agent uses is separate: `prompts/system_prompt.md`.

## Rules
1. **Knowledge.** For each folder in `knowledge/`, write a `SUMMARY.md` of its items, plus `knowledge/MASTER.md` summarizing everything.
   *Not set up yet: the folder does not exist and the approach is an open decision. See CHANGELOG.md, "Open decisions".*
2. **Start of every session.** Run `tools/crawl_knowledge.py` (create it the first time) to list what exists, then update the summaries
   and list new documents and URLs. *Waits on rule 1.*
3. **Tools.** Store every tool in the `tools/` folder. *The agent's tools currently live in `fmv/agent.py`; moving them is an open decision.*
4. **Stop and ask.** If you meet a design decision that the stack diagram (`docs/stack-diagram.png`) or the high-level descriptions
   do not cover, stop developing. Give the owner 2 to 4 options in plain language for a reader who does not code: what each means,
   effort, risk, and your recommendation. Add the options and the decision to `CHANGELOG.md`.
5. **Safety.** Never commit keys or secrets. Never open a pull request without asking. Never delete data.
6. **Sources.** Never bypass a site's blocks, logins, paywalls or terms of use. CoStar, LoopNet and Crexi are not used.
7. **Quality.** Run the tests or a real run before committing, and date every change-log entry.

## Project facts
- Python package `fmv/`. Commands: `python -m fmv seed | refresh | brief | daily | ask | chat | serve | status | search`.
- Schedule: data refresh and a briefing every weekday (GitHub Action `daily-refresh.yml`, and the Claude scheduled task that writes the briefing in the feed).
- Other markets: `markets/<name>/` holds a market's own config, prompt, seed and listings (Richmond is the first). Run with `FMV_CONFIG=markets/richmond/config.yaml python -m fmv ...`.
- Config: `config.yaml`. Hand-collected listings: `imports/listings/*.csv`. Town GIS layers are saved to `data/gis/` (not committed).
- The stack diagram: `docs/stack-diagram.png`, the owner's version 3 of 2026-12-09. It is the only version in the repo; use only this one.
