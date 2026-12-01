"""Optional multi-book line shopping via The Odds API (ODDS_API_KEY)."""
import os

import requests


def available() -> bool:
    return bool(os.environ.get("ODDS_API_KEY"))


def best_lines(cfg: dict, league: str, team_filter: str | None = None) -> list[dict]:
    oc = cfg["odds_api"]
    params = {"apiKey": os.environ["ODDS_API_KEY"], "regions": oc["regions"], "markets": "h2h,spreads,totals",
              "oddsFormat": "american"}
    if oc.get("bookmakers"):
        params["bookmakers"] = oc["bookmakers"]
    r = requests.get(f"https://api.the-odds-api.com/v4/sports/{oc['sport_keys'][league]}/odds", params=params, timeout=40)
    r.raise_for_status()
    out = []
    for ev in r.json():
        name = f"{ev['away_team']} @ {ev['home_team']}"
        if team_filter and team_filter.lower() not in name.lower():
            continue
        best: dict[str, dict] = {}
        for bk in ev.get("bookmakers", []):
            for m in bk.get("markets", []):
                for oc_ in m.get("outcomes", []):
                    key = f"{m['key']}|{oc_['name']}"
                    pt, price = oc_.get("point"), oc_["price"]
                    cur = best.get(key)
                    # better = more favorable point first, then better price
                    score = ((pt if m["key"] == "spreads" else -pt if oc_["name"] == "Over" else pt) or 0, price)
                    if cur is None or score > cur["_score"]:
                        best[key] = {"_score": score, "point": pt, "price": price, "book": bk["title"]}
        out.append({"game": name, "start": ev["commence_time"],
                    "best": {k: {kk: vv for kk, vv in v.items() if kk != "_score"} for k, v in best.items()},
                    "books": len(ev.get("bookmakers", []))})
    return out
