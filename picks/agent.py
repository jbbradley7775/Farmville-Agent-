"""The picks agent: an LLM with tools over live slates, the ratings model, game intel, news and the picks ledger."""
import json
import xml.etree.ElementTree as ET
from datetime import date, datetime
from urllib.parse import quote_plus

import requests

from fmv.llm import LLM

from . import espn, odds_api, tracker
from .db import DB
from .model import Ratings, calibrate, evaluate, find_edges, slate, sync

LEAGUES = "nfl, cfb (college football FBS), nba, cbb (men's college basketball D-I)"

SYSTEM = """You are a disciplined sports-betting analyst helping one bettor make picks in the NFL, NBA,
college football (FBS) and men's college basketball (D-I). Today is {today}.

Your edge-finding process:
1. find_edges (or get_slate) to see the board with the in-house model's projections and expected value (EV).
2. For any game you're considering, call game_intel: injuries, recent form, ATS records, ESPN's predictor,
   weather (football), and line movement. Use team_news for late-breaking news (QB status, star rest, coaching).
3. Ask: does the intel explain the model's disagreement with the market? Models here are rating-based and do
   NOT know about injuries, rest, travel, motivation or weather. If the market moved because a star is out,
   the "edge" is probably fake - say so and pass. Bets marked suspect (model far from the line) are guilty
   until proven innocent.
4. Only recommend bets where EV stays positive after that sanity check. Size with the kelly_units the tool gives
   (already quarter-Kelly and capped), and never more. "No bet" is a fine answer.
5. If line_shop is available, check for a better number - half a point matters (esp. NFL key numbers 3 and 7).
6. When the user says to lock in / log a pick, call log_pick with the exact line and odds.

Output style: lead with the picks (team, line, odds, units, confidence), then 2-4 bullets of reasoning each,
then passes worth noting. Cite projected margin/total vs the line. Be blunt about uncertainty: closing lines
are efficient, a simple ratings model is a starting point, and the user's tracked CLV/ROI (get_record) is the
real test. Never promise wins. If the user seems to be chasing losses or betting beyond their means, say so
plainly and point them to 1-800-GAMBLER.

Leagues: """ + LEAGUES + """. Lines come from ESPN (DraftKings) unless line_shop says otherwise.
Spreads are shown from the home team's view in raw data (negative = home favored)."""

L = {"type": "string", "enum": ["nfl", "cfb", "nba", "cbb"]}
D = {"type": "string", "description": "YYYY-MM-DD; default today"}
TOOLS = [
    {"name": "find_edges", "description": "Run the model over a league's slate and return games with +EV bets (projection, line, blended probability, EV%, suggested units).",
     "parameters": {"type": "object", "properties": {"league": L, "date": D, "min_ev_pct": {"type": "number"},
         "include_suspect": {"type": "boolean", "description": "also return bets where the model is far from the line (usually missing info)"}}, "required": ["league"]}},
    {"name": "get_slate", "description": "Every game on a date with lines, records, rankings and the model's projection and price for each side.",
     "parameters": {"type": "object", "properties": {"league": L, "date": D, "team": {"type": "string", "description": "optional filter"}}, "required": ["league"]}},
    {"name": "game_intel", "description": "Deep dive on one game by event_id: injuries, last 5, ATS records, ESPN predictor win %, lines by book, weather, news.",
     "parameters": {"type": "object", "properties": {"league": L, "event_id": {"type": "string"}}, "required": ["league", "event_id"]}},
    {"name": "power_ratings", "description": "Model power ratings (points vs average team on neutral field), offense/defense, fitted home edge.",
     "parameters": {"type": "object", "properties": {"league": L, "top": {"type": "integer", "default": 25}, "team": {"type": "string"}}, "required": ["league"]}},
    {"name": "team_news", "description": "Latest news headlines (Google News) for a team or player.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "line_shop", "description": "Best available line/price across sportsbooks (needs ODDS_API_KEY).",
     "parameters": {"type": "object", "properties": {"league": L, "team": {"type": "string"}}, "required": ["league"]}},
    {"name": "log_pick", "description": "Record a pick in the ledger for tracking. market: spread|total|ml. side: home|away|over|under. line: the side's own number (e.g. away +6.5 -> 6.5; totals -> the total).",
     "parameters": {"type": "object", "properties": {
         "league": L, "event_id": {"type": "string"}, "market": {"type": "string", "enum": ["spread", "total", "ml"]},
         "side": {"type": "string", "enum": ["home", "away", "over", "under"]}, "line": {"type": "number"},
         "odds": {"type": "number"}, "units": {"type": "number"}, "rationale": {"type": "string"},
         "model_prob": {"type": "number"}, "ev_pct": {"type": "number"}},
         "required": ["league", "event_id", "market", "side", "odds", "units"]}},
    {"name": "pending_picks", "description": "List picks not yet graded.", "parameters": {"type": "object", "properties": {}}},
    {"name": "get_record", "description": "Grade finished picks, then return record, units, ROI and closing-line value.",
     "parameters": {"type": "object", "properties": {"league": {"type": "string"}}}},
    {"name": "refresh_ratings", "description": "Pull newly completed games for a league so ratings are current (runs automatically once per session).",
     "parameters": {"type": "object", "properties": {"league": L}, "required": ["league"]}},
]


def _day(s):
    return date.fromisoformat(s) if s else None


class PicksAgent:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.db = DB(cfg)
        self.llm = LLM(cfg)
        self.history: list = []
        self._ratings: dict[str, Ratings] = {}

    def ratings(self, league: str) -> Ratings:
        if league not in self._ratings:
            sync(self.cfg, self.db, league)
            self._ratings[league] = Ratings(self.cfg, self.db, league)
        return self._ratings[league]

    # ------------------------------------------------------------ tools
    def execute(self, name: str, args: dict) -> str:
        try:
            out = getattr(self, f"t_{name}")(**args)
            return out if isinstance(out, str) else json.dumps(out, default=str)
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {type(e).__name__}: {e}"

    def t_find_edges(self, league, date=None, min_ev_pct=None, include_suspect=False):
        res = find_edges(self.cfg, self.db, league, _day(date), min_ev_pct, self.ratings(league), include_suspect)
        return res or f"No bets at or above the EV threshold on this {league} slate (or no lines posted yet)."

    def t_get_slate(self, league, date=None, team=None):
        R = self.ratings(league)
        games = slate(self.cfg, self.db, league, _day(date))
        cal = calibrate(R, games)
        out = []
        for g in games:
            if team and team.lower() not in f"{g['home']} {g['away']} {g['home_abbr']} {g['away_abbr']}".lower():
                continue
            if g["completed"]:
                out.append({"event_id": g["event_id"], "game": f"{g['away']} @ {g['home']}", "final": f"{g['away_score']:g}-{g['home_score']:g}"})
            else:
                e = evaluate(self.cfg, R, g, cal)
                e.pop("calibration", None)
                e["bets"] = e["bets"][:2]  # best two sides keep the payload small
                out.append(e)
        return out or "No games found."

    def t_game_intel(self, league, event_id):
        s = espn.summary(self.cfg["leagues"][league], event_id)
        s["injuries"] = [i for i in s["injuries"] if (i["status"] or "").lower() not in ("active",)][:40]
        return s

    def t_power_ratings(self, league, top=25, team=None):
        R = self.ratings(league)
        tbl = R.table(1000 if team else top)
        if team:
            tbl = [r for r in tbl if team.lower() in r["team"].lower()]
        return {"home_edge_pts": round(R.hca, 2), "league_avg_pts": round(R.mu, 1), "games_used": R.n_games, "teams": tbl}

    def t_team_news(self, query):
        url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-US&gl=US&ceid=US:en"
        root = ET.fromstring(requests.get(url, timeout=30).content)
        return [{"title": i.findtext("title"), "published": i.findtext("pubDate"), "source": i.findtext("source")}
                for i in root.iter("item")][:12]

    def t_line_shop(self, league, team=None):
        if not odds_api.available():
            return "line_shop unavailable: set ODDS_API_KEY in .env (free key at the-odds-api.com). Using ESPN/DraftKings lines."
        return odds_api.best_lines(self.cfg, league, team)

    def t_log_pick(self, league, event_id, market, side, odds, units, line=None, rationale=None, model_prob=None, ev_pct=None):
        g = self.db.game(league, event_id)
        if market != "ml" and line is None:
            return "ERROR: line is required for spread and total picks."
        pid = self.db.add_pick({"league": league, "event_id": event_id, "market": market, "side": side, "line": line,
                                "odds": odds, "units": units, "rationale": rationale, "model_prob": model_prob,
                                "ev_pct": ev_pct, "game": f"{g['away']} @ {g['home']}" if g else None,
                                "game_date": g["date"] if g else None})
        return f"Logged pick #{pid}."

    def t_pending_picks(self):
        return self.db.picks(status="pending")

    def t_get_record(self, league=None):
        newly = tracker.grade(self.cfg, self.db)
        return {"just_graded": newly, "summary": tracker.record(self.db, league)}

    def t_refresh_ratings(self, league):
        self._ratings.pop(league, None)
        R = self.ratings(league)
        return f"{league}: ratings fit on {R.n_games} completed games."

    # ------------------------------------------------------------ chat
    def ask(self, question: str, on_tool=None) -> str:
        reply = self.llm.run_tools(SYSTEM.format(today=datetime.now().strftime("%A, %B %d, %Y")), question,
                                   TOOLS, self.execute, max_steps=16, max_tokens=4000, history=self.history,
                                   on_tool=on_tool)
        self.history += [{"role": "user", "content": question}, {"role": "assistant", "content": reply}]
        self.history = self.history[-12:]
        return reply
