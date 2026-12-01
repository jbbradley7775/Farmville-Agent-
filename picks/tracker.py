"""Grade logged picks from final scores and report record, units, ROI and closing-line value (CLV)."""
from . import espn
from .db import DB
from .model import decimal_odds, implied_prob


def _outcome(p: dict, hs: float, as_: float) -> str:
    m, side = p["market"], p["side"]
    if m == "ml":
        if hs == as_:
            return "push"
        return "win" if (hs > as_) == (side == "home") else "loss"
    if m == "spread":
        diff = (hs - as_ if side == "home" else as_ - hs) + p["line"]
    elif m == "total":
        diff = (hs + as_ - p["line"]) * (1 if side == "over" else -1)
    else:
        return "pending"
    return "push" if diff == 0 else ("win" if diff > 0 else "loss")


def _closing(p: dict, odds: dict | None):
    if not odds:
        return None, None
    m, s = p["market"], p["side"]
    if m == "spread" and odds.get("spread_home") is not None:
        line = odds["spread_home"] if s == "home" else -odds["spread_home"]
        return line, odds.get("spread_home_odds" if s == "home" else "spread_away_odds")
    if m == "total":
        return odds.get("total"), odds.get("over_odds" if s == "over" else "under_odds")
    if m == "ml":
        return None, odds.get("ml_home" if s == "home" else "ml_away")
    return None, None


def grade(cfg: dict, db: DB) -> list[dict]:
    graded = []
    for p in db.picks(status="pending"):
        lc = cfg["leagues"][p["league"]]
        try:
            s = espn.summary(lc, p["event_id"])
        except Exception:  # noqa: BLE001
            continue
        if not s.get("completed"):
            if s.get("status") in ("STATUS_POSTPONED", "STATUS_CANCELED"):
                db.grade_pick(p["id"], "void", 0.0, None, None)
            continue
        sc = {t["side"]: t["score"] for t in s["teams"]}
        res = _outcome(p, sc["home"], sc["away"])
        units = p["units"] or 1.0
        ru = {"win": units * (decimal_odds(p["odds"] or -110) - 1), "loss": -units}.get(res, 0.0)
        g = db.game(p["league"], p["event_id"])
        cl, co = _closing(p, g["odds"] if g else None)
        db.grade_pick(p["id"], res, round(ru, 3), cl, co)
        graded.append({"id": p["id"], "game": p["game"], "pick": f"{p['market']} {p['side']} {p['line'] or ''}".strip(),
                       "result": res, "units": round(ru, 2), "final": f"{sc['away']:g}-{sc['home']:g}"})
    return graded


def record(db: DB, league: str | None = None) -> dict:
    rows = [p for p in db.picks(league=league, limit=100000) if p["status"] in ("win", "loss", "push")]
    out = {"bets": len(rows)}
    if not rows:
        return out | {"pending": len(db.picks(status="pending", league=league))}
    w = sum(p["status"] == "win" for p in rows)
    l_ = sum(p["status"] == "loss" for p in rows)
    risked = sum(p["units"] or 1 for p in rows)
    net = sum(p["result_units"] or 0 for p in rows)
    clv = []
    for p in rows:
        if p["market"] in ("spread", "total") and p["close_line"] is not None and p["line"] is not None:
            # points of CLV: positive = you beat the close
            d = p["line"] - p["close_line"]
            clv.append(-d if (p["market"] == "total" and p["side"] == "over") else d)
        elif p["market"] == "ml" and p["close_odds"] and p["odds"]:
            clv.append(100 * (implied_prob(p["close_odds"]) - implied_prob(p["odds"])))
    by = {}
    for p in rows:
        k = f"{p['league']}/{p['market']}"
        b = by.setdefault(k, {"w": 0, "l": 0, "p": 0, "units": 0.0})
        b[p["status"][0]] += 1
        b["units"] = round(b["units"] + (p["result_units"] or 0), 2)
    return out | {"record": f"{w}-{l_}-{len(rows) - w - l_}", "win_pct": round(100 * w / max(1, w + l_), 1),
                  "units_net": round(net, 2), "roi_pct": round(100 * net / risked, 1),
                  "avg_clv": round(sum(clv) / len(clv), 2) if clv else None, "clv_samples": len(clv),
                  "beat_close_pct": round(100 * sum(c > 0 for c in clv) / len(clv), 1) if clv else None,
                  "by_market": by, "pending": len(db.picks(status="pending", league=league))}
