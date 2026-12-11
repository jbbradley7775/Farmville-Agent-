# Richmond, VA commercial and residential agent

A second market built from the same code as the Farmville agent (the `fmv/` package). Only the settings, the system prompt, the starter notes and the hand-collected listings are different. Nothing here changes how the Farmville agent runs.

**Area covered:** the Richmond metro (CBSA 40060), with Richmond city, Henrico, Chesterfield and Hanover counties tracked separately.

## Run it
From the repository root:

```bash
export FMV_CONFIG=markets/richmond/config.yaml
python -m fmv seed       # first time only: loads the starter notes in markets/richmond/seed/
python -m fmv refresh    # fetch every source, store numbers, flag changes
python -m fmv brief      # write today's briefing to markets/richmond/data/briefings/
python -m fmv chat       # ask questions (needs a model: see the main README, including the free local Ollama option)
```
Data is kept in `markets/richmond/data/` (not committed). A GitHub Action, `.github/workflows/richmond-daily.yml`, does the same every weekday at about 6:47 AM Eastern once it is on the default branch.

## Sources
| Source | What it gives | Status |
|---|---|---|
| Richmond BizSense (news feed) | commercial deals, development, business news | working (robots.txt allows) |
| City of Richmond: planning commission, planning news, economic development, press releases | zoning cases, agendas, announcements | working |
| Henrico planning page and news feed; Chesterfield and Hanover news pages; Henrico Citizen front page; PlanRVA | county announcements and regional planning | working |
| Virginia Mercury, Cardinal News (feeds) | statewide news: data centers, housing policy, Richmond stories | working |
| WRIC, WTVR, NBC12 (feeds) | local TV news; general, so mostly off-topic | working |
| Zillow Home Value Index (metro + 4 jurisdictions) | home values, monthly | working |
| Realtor.com research (metro + 4 jurisdictions) | asking price, active listings, days on market, price cuts | working |
| FRED | 30-yr and 15-yr mortgage rates; FHFA house price index for the metro | working |
| Hand-collected listings | `imports/listings/*.csv` | empty, ready for rows |
| **Richmond Times-Dispatch** | local news | **blocked**: richmond.com answers automated requests with HTTP 429, so it is not read (project rule 6). Paste stories into a chat, or see CHANGELOG open decision 13 |
| CoStar, LoopNet, Crexi, Redfin pages, Realtor.com pages, Greater Richmond Partnership | | not used (no subscription or blocked) |
| Richmond parcel / GIS maps | | not built yet (open decision 14), so the `gis_query` tool has no Richmond data |
| Census ACS | income, rent, tenure | off until a free `CENSUS_API_KEY` exists |

## Files
- `config.yaml`: the settings. `prompts/system_prompt.md`: the instructions the agent follows. `seed/`: starter notes. `imports/listings/`: hand-collected listings (copy `_template.csv`).
