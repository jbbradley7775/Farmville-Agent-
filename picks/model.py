"""Ratings model + betting math.

Ratings: recency-weighted ridge regression on capped scoring margins (power rating + home edge),
and a second fit on points scored (offense / defense) for totals. Projections become probabilities
with a normal distribution, are blended with the no-vig market price, and priced as expected value.
"""
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import numpy as np

from . import espn

MIN_GAMES = 3
OTHER = "__other__"
from .db import DB

# ----------------------------------------------------------------- betting math


def norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def decimal_odds(american: float) -> float:
    return 1 + (100 / abs(american) if american < 0 else american / 100)


def implied_prob(american: float) -> float:
    return 1 / decimal_odds(american)


def no_vig(a: float | None, b: float | None) -> tuple[float, float] | None:
    if a is None or b is None:
        return None
    pa, pb = implied_prob(a), implied_prob(b)
    return pa / (pa + pb), pb / (pa + pb)


def ev_pct(p: float, american: float) -> float:
    return 100 * (p * decimal_odds(american) - 1)


def kelly_units(p: float, american: float, cfg: dict) -> float:
    b = decimal_odds(american) - 1
    f = (p * b - (1 - p)) / b
    if f <= 0:
        return 0.0
    bk = cfg["bankroll"]
    units = f * bk["kelly_fraction"] * 100 / bk["unit_pct"]
    return round(min(units, bk["max_units"]) * 4) / 4  # nearest quarter unit


# ----------------------------------------------------------------- data sync


def sync(cfg: dict, db: DB, league: str, verbose: bool = False) -> int:
    """Pull every day in the lookback window not yet cached as final. Returns games stored."""
    lc = cfg["leagues"][league]
    end = espn.today()
    start = end - timedelta(days=lc["lookback_days"])
    done = db.synced(league)
    days = [d for d in espn.daterange(start, end) if d.isoformat() not in done]

    def pull(d):
        try:
            return d, espn.scoreboard(league, lc, d)
        except Exception as e:  # noqa: BLE001
            return d, e

    n = 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        for d, games in ex.map(pull, days):
            if isinstance(games, Exception):
                if verbose:
                    print(f"  {league} {d}: {games}")
                continue
            if games:
                db.upsert_games(games)
                n += len(games)
            # a day is settled once every game on it is final and it is in the past
            if d < end - timedelta(days=1) and all(g["completed"] or g["status"] in
                                                   ("STATUS_POSTPONED", "STATUS_CANCELED") for g in games):
                db.mark_synced(league, d.isoformat())
    if verbose:
        print(f"{league}: checked {len(days)} days, stored {n} games")
    return n


# ----------------------------------------------------------------- ratings


class Ratings:
    def __init__(self, cfg: dict, db: DB, league: str):
        self.cfg, self.league = cfg, league
        lc = self.lc = cfg["leagues"][league]
        since = (datetime.now(timezone.utc) - timedelta(days=lc["lookback_days"])).isoformat()
        games = db.completed_games(league, since)
        self.n_games = len(games)
        self.names: dict[str, str] = {}
        self.games_played: dict[str, int] = {}
        for g in games:
            self.names[g["home_id"]], self.names[g["away_id"]] = g["home"], g["away"]
            for t in (g["home_id"], g["away_id"]):
                self.games_played[t] = self.games_played.get(t, 0) + 1
        # Opponents seen only once or twice (FCS / non-D-I teams in buy games) are pooled into one "other"
        # team. Fitting them individually would hand their blowout losses to home-field advantage.
        self.alias = {t: (t if n >= MIN_GAMES else OTHER) for t, n in self.games_played.items()}
        if OTHER in self.alias.values():
            self.names[OTHER] = "(other / lower-division teams)"
        self.teams = sorted(set(self.alias.values()))
        self.ix = {t: i for i, t in enumerate(self.teams)}
        self.rating = {t: 0.0 for t in self.teams}
        self.off = {t: 0.0 for t in self.teams}
        self.dfn = {t: 0.0 for t in self.teams}
        self.hca, self.mu = lc["hca"], 0.0
        if self.n_games >= 10:
            self._fit(games)

    def _fit(self, games):
        lc, T = self.lc, len(self.teams)
        now = datetime.now(timezone.utc)
        hl, cap = lc["half_life_days"], lc["mov_cap"]
        w = np.array([0.5 ** ((now - datetime.fromisoformat(g["date"].replace("Z", "+00:00"))).days / hl) for g in games])
        lam = 2.0  # ridge strength (in "games" worth of shrinkage toward average)

        # --- margin model:  margin = hca*(not neutral) + r_home - r_away
        X = np.zeros((len(games), T + 1))
        y = np.zeros(len(games))
        for k, g in enumerate(games):
            X[k, self.ix[self.alias[g["home_id"]]]] = 1
            X[k, self.ix[self.alias[g["away_id"]]]] = -1
            X[k, T] = 0 if g["neutral"] else 1
            y[k] = max(-cap, min(cap, g["home_score"] - g["away_score"]))
        # ridge on ratings. Home edge is pinned to its configured value unless fit_hca is on: unbalanced
        # early-season schedules (good teams hosting weak ones) make a fitted home edge unreliable.
        hw = math.sqrt(40) if lc.get("fit_hca") else 1000.0
        sw = np.sqrt(w)
        A = np.vstack([X * sw[:, None], np.hstack([np.eye(T) * math.sqrt(lam), np.zeros((T, 1))]),
                       np.hstack([np.zeros((1, T)), [[hw]]])])
        b = np.concatenate([y * sw, np.zeros(T), [hw * lc["hca"]]])
        sol = np.linalg.lstsq(A, b, rcond=None)[0]
        real = [self.ix[t] for t in self.teams if t != OTHER]
        r = sol[:T] - sol[real].mean()
        self.rating = {t: float(r[self.ix[t]]) for t in self.teams}
        self.hca = float(sol[T])

        # --- points model: pts = mu + off_team - def_opp ± hca/2   (def > 0 = good defense)
        X2 = np.zeros((2 * len(games), 2 * T + 1))
        y2 = np.zeros(2 * len(games))
        w2 = np.repeat(w, 2)
        for k, g in enumerate(games):
            h, a = self.ix[self.alias[g["home_id"]]], self.ix[self.alias[g["away_id"]]]
            ha = 0 if g["neutral"] else self.hca / 2
            X2[2 * k, [h, T + a, 2 * T]] = [1, -1, 1]; y2[2 * k] = g["home_score"] - ha
            X2[2 * k + 1, [a, T + h, 2 * T]] = [1, -1, 1]; y2[2 * k + 1] = g["away_score"] + ha
        sw2 = np.sqrt(w2)
        reg = np.hstack([np.eye(2 * T) * math.sqrt(lam), np.zeros((2 * T, 1))])
        sol2 = np.linalg.lstsq(np.vstack([X2 * sw2[:, None], reg]), np.concatenate([y2 * sw2, np.zeros(2 * T)]),
                               rcond=None)[0]
        self.mu = float(sol2[2 * T])
        self.off = {t: float(sol2[self.ix[t]]) for t in self.teams}
        self.dfn = {t: float(sol2[T + self.ix[t]]) for t in self.teams}

    def known(self, team_id: str) -> bool:
        return self.games_played.get(team_id, 0) >= MIN_GAMES

    def _k(self, team_id: str) -> str:
        k = self.alias.get(team_id, OTHER)
        return k if k in self.ix else ""

    def project(self, home_id: str, away_id: str, neutral: bool) -> dict:
        hca = 0 if neutral else self.hca
        h, a = self._k(home_id), self._k(away_id)
        margin = hca + self.rating.get(h, 0) - self.rating.get(a, 0)
        hp = self.mu + self.off.get(h, 0) - self.dfn.get(a, 0) + hca / 2
        ap = self.mu + self.off.get(a, 0) - self.dfn.get(h, 0) - hca / 2
        return {"home_margin": round(margin, 1), "total": round(hp + ap, 1),
                "home_pts": round(hp, 1), "away_pts": round(ap, 1),
                "home_win_prob": round(norm_cdf(margin / self.lc["sigma_margin"]), 3),
                "low_sample": not (self.known(home_id) and self.known(away_id))}

    def table(self, top: int = 25) -> list[dict]:
        rows = sorted(self.teams, key=lambda t: -self.rating[t])
        return [{"rank": i + 1, "team": self.names[t], "rating": round(self.rating[t], 1),
                 "off": round(self.off[t], 1), "def": round(self.dfn[t], 1), "games": self.games_played.get(t, 0)}
                for i, t in enumerate(r for r in rows if r != OTHER)][:top]


# ----------------------------------------------------------------- game evaluation


def calibrate(R: Ratings, games: list[dict]) -> dict:
    """Map raw projections onto the market's scale using today's slate.

    Early-season ratings are compressed (ridge shrinkage, few games) and league scoring drifts, which shows up as
    every favorite looking too short and every total too high. Fitting line ~ a + b * model across the slate removes
    that common bias so only game-specific disagreements remain. Needs at least 6 lined games, else identity."""
    pm, lm, pt, lt = [], [], [], []
    for g in games:
        o = g.get("odds") or {}
        if g["completed"]:
            continue
        pr = R.project(g["home_id"], g["away_id"], g["neutral"])
        if o.get("spread_home") is not None:
            pm.append(pr["home_margin"]); lm.append(-o["spread_home"])
        if o.get("total") is not None:
            pt.append(pr["total"]); lt.append(o["total"])
    cal = {"m_a": 0.0, "m_b": 1.0, "t_c": 0.0, "games": len(pm)}
    if len(pm) >= 6 and np.var(pm) > 0:
        b, a = np.polyfit(pm, lm, 1)
        b = float(min(1.6, max(0.8, b)))
        cal["m_b"], cal["m_a"] = round(b, 3), round(float(np.mean(lm) - b * np.mean(pm)), 2)
    if len(pt) >= 6:
        cal["t_c"] = round(float(np.mean(lt) - np.mean(pt)), 2)
    return cal


def evaluate(cfg: dict, R: Ratings, g: dict, cal: dict | None = None) -> dict:
    """Project a scheduled game and price every market ESPN has a line for."""
    lc, o = R.lc, g.get("odds") or {}
    proj = R.project(g["home_id"], g["away_id"], g["neutral"])
    if cal:
        proj["raw_margin"], proj["raw_total"] = proj["home_margin"], proj["total"]
        proj["home_margin"] = round(cal["m_a"] + cal["m_b"] * proj["home_margin"], 1)
        proj["total"] = round(proj["total"] + cal["t_c"], 1)
        proj["home_win_prob"] = round(norm_cdf(proj["home_margin"] / lc["sigma_margin"]), 3)
    w = lc.get("model_weight", cfg["model_weight"]) * (0.5 if proj["low_sample"] else 1.0)
    juice = cfg["edges"]["default_juice"]
    bets = []

    gap_m = proj["home_margin"] + o["spread_home"] if o.get("spread_home") is not None else None
    gap_t = proj["total"] - o["total"] if o.get("total") is not None else None
    suspect_side = gap_m is not None and abs(gap_m) > lc.get("max_gap", 99)
    suspect_total = gap_t is not None and abs(gap_t) > lc.get("max_total_gap", 99)

    def add(market, side, label, line, price, p_model, p_market):
        price = price if price is not None else juice
        p = w * p_model + (1 - w) * p_market if p_market is not None else p_model
        bets.append({"market": market, "side": side, "pick": label, "line": line, "odds": price,
                     "model_prob": round(p_model, 3), "market_prob": round(p_market, 3) if p_market else None,
                     "blended_prob": round(p, 3), "ev_pct": round(ev_pct(p, price), 1),
                     "kelly_units": kelly_units(p, price, cfg),
                     "suspect": suspect_total if market == "total" else suspect_side})

    sm, st = lc["sigma_margin"], lc["sigma_total"]
    if o.get("spread_home") is not None:
        s = o["spread_home"]
        p_home = norm_cdf((proj["home_margin"] + s) / sm)
        nv = no_vig(o.get("spread_home_odds"), o.get("spread_away_odds")) or (0.5, 0.5)
        add("spread", "home", f"{g['home_abbr']} {s:+g}", s, o.get("spread_home_odds"), p_home, nv[0])
        add("spread", "away", f"{g['away_abbr']} {-s:+g}", -s, o.get("spread_away_odds"), 1 - p_home, nv[1])
    if o.get("total") is not None:
        t = o["total"]
        p_over = 1 - norm_cdf((t - proj["total"]) / st)
        nv = no_vig(o.get("over_odds"), o.get("under_odds")) or (0.5, 0.5)
        add("total", "over", f"Over {t:g}", t, o.get("over_odds"), p_over, nv[0])
        add("total", "under", f"Under {t:g}", t, o.get("under_odds"), 1 - p_over, nv[1])
    if o.get("ml_home") is not None and o.get("ml_away") is not None:
        nv = no_vig(o["ml_home"], o["ml_away"])
        cap = cfg["edges"].get("max_ml_odds", 300)
        # normal-tail win probabilities are unreliable for big underdogs, so longshot MLs are skipped
        if o["ml_home"] <= cap:
            add("ml", "home", f"{g['home_abbr']} ML", None, o["ml_home"], proj["home_win_prob"], nv[0])
        if o["ml_away"] <= cap:
            add("ml", "away", f"{g['away_abbr']} ML", None, o["ml_away"], 1 - proj["home_win_prob"], nv[1])

    return {"event_id": g["event_id"], "league": g["league"], "game": f"{g['away']} @ {g['home']}",
            "start": g["date"], "status": g["status"], "neutral": g["neutral"],
            "ranks": {"home": g.get("home_rank"), "away": g.get("away_rank")},
            "records": {"home": g.get("home_record"), "away": g.get("away_record")},
            "line": o.get("details"), "total_line": o.get("total"), "book": o.get("book"),
            "line_move": {"spread_open": o.get("spread_home_open"), "spread_now": o.get("spread_home"),
                          "total_open": o.get("total_open"), "total_now": o.get("total")},
            "projection": proj, "calibration": cal,
            "model_vs_line": {"margin_gap": None if gap_m is None else round(gap_m, 1),
                              "total_gap": None if gap_t is None else round(gap_t, 1),
                              "note": "suspect = gap beyond max_gap; check injuries/news before trusting"
                              if suspect_side or suspect_total else None},
            "bets": sorted(bets, key=lambda b: -b["ev_pct"])}


def slate(cfg: dict, db: DB, league: str, day=None) -> list[dict]:
    games = espn.scoreboard(league, cfg["leagues"][league], day or espn.today())
    db.upsert_games(games)
    return games


def find_edges(cfg: dict, db: DB, league: str, day=None, min_ev: float | None = None, R: Ratings | None = None,
               include_suspect: bool = False):
    min_ev = cfg["edges"]["min_ev_pct"] if min_ev is None else min_ev
    R = R or Ratings(cfg, db, league)
    games = slate(cfg, db, league, day)
    cal = calibrate(R, games)
    out = []
    for g in games:
        if g["completed"] or g["status"] not in ("STATUS_SCHEDULED", "STATUS_DELAYED"):
            continue
        e = evaluate(cfg, R, g, cal)
        e["bets"] = [b for b in e["bets"] if b["ev_pct"] >= min_ev and b["kelly_units"] > 0
                     and (include_suspect or not b["suspect"])]
        if e["bets"]:
            out.append(e)
    return sorted(out, key=lambda e: -e["bets"][0]["ev_pct"])
