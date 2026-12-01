# Sports Picks Agent

An agent for betting picks in the **NFL, NBA, college football (FBS) and men's college basketball (D-I)**.
It blends a ratings model with the betting market, then has Claude check each candidate against injuries,
news, form and line movement before recommending anything. Every pick is logged and graded, so the record
shows over time whether the picks are any good.

```
 ESPN scores ──► SQLite cache ──► power ratings (margin + off/def) ──┐
 ESPN lines (DraftKings) ────────────────────────────────────────────┼──► projections ─► calibrate to market
 The Odds API (optional, all books) ─────────────────────────────────┘          │
                                                                                ▼
          injuries · last 5 · ATS · ESPN predictor · weather · news  ◄── LLM agent ──► picks ──► ledger ──► grade / ROI / CLV
```

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env            # ANTHROPIC_API_KEY for the agent; ODDS_API_KEY optional
python -m picks sync            # first run pulls this season's games (about 40 s)
python -m picks edges           # today's +EV bets in all four leagues (no LLM needed)
python -m picks chat            # talk to the agent
```

Things to ask it:
- "What are your best NBA plays tonight?"
- "Give me 3 college football picks for Saturday (2026-12-05) and explain each."
- "Is there value on Georgia -8.5? Check injuries first."
- "Lock in Iowa +1.5 at -102 for 1.5 units."
- "How am I doing this month? Am I beating the closing line?"

## Commands

| Command | What it does |
|---|---|
| `python -m picks edges [nfl cbb ...] [--date YYYY-MM-DD] [--min-ev 3]` | Model's +EV bets |
| `python -m picks slate nba [--date ...]` | Every game: line, model projection, best side |
| `python -m picks ratings cfb --top 25` | Power ratings |
| `python -m picks ask "..."` / `chat` | The agent |
| `python -m picks log cbb 401921874 spread away -102 --line 1.5 --units 1.5` | Log a pick by hand |
| `python -m picks picks` / `grade` / `record` | Ledger, grading, record + ROI + CLV |

## How the model works

1. **Ratings.** A recency-weighted ridge regression on capped scoring margins gives each team a power rating
   (points better than average on a neutral field). A second fit on points scored gives offense and defense
   ratings for totals. Opponents seen fewer than 3 times (FCS, non-D-I) are pooled into one team. Home edge is
   fixed per league, because early-season schedules make a fitted value unreliable.
2. **Calibration.** Each day, projections are mapped onto the market's scale (`line ≈ a + b × model`). This
   removes shared bias, such as early-season ratings being too compressed, and leaves the game-specific
   disagreements.
3. **Pricing.** Margins and totals become cover and win probabilities using a normal distribution with a
   per-league sigma. These are blended with the no-vig market probability (`model_weight`, 0.3 by default and
   0.2 for CBB), then priced as expected value with quarter-Kelly unit sizing, capped at 3u.
4. **Guards.** If the model's number differs from the line by more than a set gap (5 pts NFL, 6 NBA, 7 CBB,
   9 CFB), the bet is marked **suspect** and dropped. A gap that size usually means the market knows something
   the model doesn't (a QB out, a star resting). Moneylines on underdogs longer than +300 are skipped.
5. **Agent review.** The LLM checks each candidate against injuries, news, ATS, recent form, weather and line
   movement, and passes when the "edge" turns out to be missing information.

All of these settings are in `picks.yaml`.

## Read this before betting real money

- Closing lines are very efficient. A ratings model with no injury or lineup data **will not** beat them
  on its own. It's a filter that points you to games worth looking at.
- The number to watch is **CLV** (closing-line value) in `python -m picks record`. If you're consistently getting
  better numbers than the close, you probably have an edge. Win/loss over a few dozen bets is mostly noise.
- Early in the season, and in college basketball (360 teams, about 8 games each by December), ratings are
  noisy. Bet smaller.
- Lines come from DraftKings through ESPN. Shopping across books (`ODDS_API_KEY`) is often worth more than the model.
- Bet only what you can afford to lose. Problem gambling help: **1-800-GAMBLER**.
