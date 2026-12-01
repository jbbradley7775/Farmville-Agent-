"""ESPN public site API: scoreboards (with DraftKings lines), game summaries (injuries, ATS, form, predictor).
No key needed. Date-range queries are not supported, so history is pulled one day at a time and cached."""
from datetime import date, datetime, timedelta

import requests

BASE = "https://site.api.espn.com/apis/site/v2/sports"
UA = {"User-Agent": "Mozilla/5.0 (sports-picks-agent research use)"}


def _get(url: str, params: dict | None = None) -> dict:
    r = requests.get(url, params=params, headers=UA, timeout=40)
    r.raise_for_status()
    return r.json()


def _num(v):
    """'-3.5' / 'o238.5' / 'u41' / '+135' / 'EVEN' / -110 -> float or None."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().lower().lstrip("ou")
    if s in ("even", "ev", "pk", "pick"):
        return 100.0 if "ev" in str(v).lower() else 0.0
    try:
        return float(s.replace("+", ""))
    except ValueError:
        return None


def _side(market: dict, side: str, which: str = "close"):
    m = (market or {}).get(side) or {}
    return m.get(which) or {}


def parse_odds(comp: dict) -> dict | None:
    odds = comp.get("odds") or []
    if not odds:
        return None
    o = odds[0]
    ps, ml, tot = o.get("pointSpread") or {}, o.get("moneyline") or {}, o.get("total") or {}
    out = {
        "book": (o.get("provider") or {}).get("name"),
        "spread_home": _num(_side(ps, "home").get("line")),
        "spread_home_odds": _num(_side(ps, "home").get("odds")),
        "spread_away_odds": _num(_side(ps, "away").get("odds")),
        "spread_home_open": _num(_side(ps, "home", "open").get("line")),
        "ml_home": _num(_side(ml, "home").get("odds")),
        "ml_away": _num(_side(ml, "away").get("odds")),
        "ml_home_open": _num(_side(ml, "home", "open").get("odds")),
        "total": _num(_side(tot, "over").get("line")),
        "over_odds": _num(_side(tot, "over").get("odds")),
        "under_odds": _num(_side(tot, "under").get("odds")),
        "total_open": _num(_side(tot, "over", "open").get("line")),
        "details": o.get("details"),
    }
    if out["spread_home"] is None and o.get("spread") is not None:
        out["spread_home"] = _num(o.get("spread"))
    if out["total"] is None and o.get("overUnder") is not None:
        out["total"] = _num(o.get("overUnder"))
    return out


def parse_event(league: str, ev: dict) -> dict:
    comp = ev["competitions"][0]
    teams = {c["homeAway"]: c for c in comp["competitors"]}
    h, a = teams["home"], teams["away"]
    st = comp["status"]["type"]

    def rec(c):
        return {r.get("type") or r.get("name"): r.get("summary") for r in c.get("records") or []}

    def rank(c):
        r = (c.get("curatedRank") or {}).get("current")
        return r if r and r < 99 else None

    return {
        "league": league,
        "event_id": ev["id"],
        "date": ev["date"],
        "name": ev.get("shortName") or ev.get("name"),
        "status": st.get("name"),
        "completed": bool(st.get("completed")),
        "neutral": bool(comp.get("neutralSite")),
        "venue": (comp.get("venue") or {}).get("fullName"),
        "home_id": h["team"]["id"], "home": h["team"].get("displayName"), "home_abbr": h["team"].get("abbreviation"),
        "away_id": a["team"]["id"], "away": a["team"].get("displayName"), "away_abbr": a["team"].get("abbreviation"),
        "home_score": _num(h.get("score")), "away_score": _num(a.get("score")),
        "home_record": rec(h), "away_record": rec(a),
        "home_rank": rank(h), "away_rank": rank(a),
        "odds": parse_odds(comp),
        "broadcast": ", ".join(n for b in comp.get("broadcasts") or [] for n in b.get("names", [])),
    }


def scoreboard(league: str, lcfg: dict, day: date) -> list[dict]:
    params = {"dates": day.strftime("%Y%m%d"), "limit": 500}
    if lcfg.get("groups"):
        params["groups"] = lcfg["groups"]
    data = _get(f"{BASE}/{lcfg['path']}/scoreboard", params)
    out = []
    for ev in data.get("events", []):
        try:
            out.append(parse_event(league, ev))
        except (KeyError, IndexError):
            continue
    return out


def summary(lcfg: dict, event_id: str) -> dict:
    """Condensed game summary: injuries, last-five, ATS, ESPN predictor, pickcenter lines, news, final score."""
    d = _get(f"{BASE}/{lcfg['path']}/summary", {"event": event_id})
    out = {"event_id": event_id}

    hdr = (d.get("header") or {}).get("competitions") or [{}]
    comp = hdr[0]
    out["status"] = ((comp.get("status") or {}).get("type") or {}).get("name")
    out["completed"] = bool(((comp.get("status") or {}).get("type") or {}).get("completed"))
    out["teams"] = [{"side": c.get("homeAway"), "team": (c.get("team") or {}).get("displayName"),
                     "score": _num(c.get("score")), "winner": c.get("winner")} for c in comp.get("competitors", [])]

    inj = []
    for t in d.get("injuries") or []:
        team = (t.get("team") or {}).get("displayName")
        for i in t.get("injuries") or []:
            a = i.get("athlete") or {}
            det = i.get("details") or {}
            inj.append({"team": team, "player": a.get("displayName"),
                        "pos": (a.get("position") or {}).get("abbreviation"), "status": i.get("status"),
                        "injury": " ".join(x for x in (det.get("type"), det.get("detail")) if x) or None,
                        "return": det.get("returnDate")})
    out["injuries"] = inj

    form = []
    for t in d.get("lastFiveGames") or []:
        g = [{"date": (e.get("gameDate") or "")[:10], "vs": (e.get("opponent") or {}).get("abbreviation"),
              "at_vs": e.get("atVs"), "result": e.get("gameResult"), "score": e.get("score")}
             for e in t.get("events") or []]
        form.append({"team": (t.get("team") or {}).get("displayName"), "last5": g})
    out["recent_form"] = form

    ats = []
    for t in d.get("againstTheSpread") or []:
        ats.append({"team": (t.get("team") or {}).get("displayName"),
                    "records": {r.get("type") or r.get("name") or str(k): r.get("summary")
                                for k, r in enumerate(t.get("records") or [])}})
    out["ats"] = ats

    p = d.get("predictor") or {}
    if p:
        out["espn_predictor"] = {"home_win_pct": _num((p.get("homeTeam") or {}).get("gameProjection")),
                                 "away_win_pct": _num((p.get("awayTeam") or {}).get("gameProjection"))}

    out["lines"] = [{"book": (pc.get("provider") or {}).get("name"), "details": pc.get("details"),
                     "spread": pc.get("spread"), "total": pc.get("overUnder")} for pc in d.get("pickcenter") or []]
    out["news"] = [{"headline": n.get("headline"), "published": n.get("published"),
                    "description": (n.get("description") or "")[:300]}
                   for n in ((d.get("news") or {}).get("articles") or [])[:6]]
    gi = d.get("gameInfo") or {}
    if gi.get("weather"):
        w = gi["weather"]
        out["weather"] = {"temp": w.get("temperature"), "conditions": w.get("displayValue"),
                          "precip": w.get("precipitation"), "gust": w.get("gust")}
    return out


def today() -> date:
    return datetime.now().date()


def daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)
