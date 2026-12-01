"""CLI:  python -m picks <command>

  sync [league...]               pull completed games for ratings (first run takes a minute)
  edges [league...] [--date D]   +EV bets from the model (no LLM needed)
  slate LEAGUE [--date D]        every game with projection vs line
  ratings LEAGUE [--top N]       power ratings
  ask "question"                 one-shot question to the agent
  chat                           interactive session with the agent
  grade                          grade finished picks
  record [--league L]            record, units, ROI, CLV
  picks                          list logged picks
  log LEAGUE EVENT_ID MARKET SIDE ODDS [--line X] [--units U]    log a pick by hand
Leagues: nfl, cfb, nba, cbb
"""
import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

import yaml

from fmv.config import _load_dotenv

ALL = ["nfl", "cfb", "nba", "cbb"]


def load_config(path: str | None = None) -> dict:
    root = Path(path or os.environ.get("PICKS_CONFIG", "picks.yaml")).resolve()
    _load_dotenv(root.parent / ".env")
    cfg = yaml.safe_load(root.read_text())
    d = Path(cfg["storage"]["dir"])
    d = d if d.is_absolute() else root.parent / d
    d.mkdir(parents=True, exist_ok=True)
    cfg["storage"]["dir"] = str(d)
    return cfg


def _fmt_odds(o):
    return f"{o:+.0f}" if o is not None else "n/a"


def fav(g, home_margin):
    """Projected margin written like a line: 'DET -7.1'."""
    if abs(home_margin) < 0.05:
        return "PK"
    return f"{g['home_abbr']} {-home_margin:+.1f}" if home_margin > 0 else f"{g['away_abbr']} {home_margin:+.1f}"


def print_edges(res):
    if not res:
        print("  (no +EV bets above threshold)")
    for e in res:
        p = e["projection"]
        print(f"\n  {e['game']}   [{e['start'][:16].replace('T', ' ')}Z]  id={e['event_id']}")
        print(f"    line {e['line']} / {e['total_line']}   model: home {p['home_margin']:+.1f}, total {p['total']:.1f}"
              + ("   (low sample)" if p["low_sample"] else ""))
        for b in e["bets"]:
            print(f"    -> {b['pick']:<18} {_fmt_odds(b['odds']):>5}  p={b['blended_prob']:.3f} "
                  f"(model {b['model_prob']:.3f} / mkt {b['market_prob'] or 0:.3f})  EV {b['ev_pct']:+.1f}%  {b['kelly_units']}u")


def main(argv=None):
    p = argparse.ArgumentParser(prog="picks", description="Sports picks agent (NFL, NBA, CFB, CBB)")
    p.add_argument("--config")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync"); s.add_argument("leagues", nargs="*")
    e = sub.add_parser("edges"); e.add_argument("leagues", nargs="*"); e.add_argument("--date"); e.add_argument("--min-ev", type=float)
    sl = sub.add_parser("slate"); sl.add_argument("league", choices=ALL); sl.add_argument("--date")
    r = sub.add_parser("ratings"); r.add_argument("league", choices=ALL); r.add_argument("--top", type=int, default=25)
    a = sub.add_parser("ask"); a.add_argument("question", nargs="+")
    sub.add_parser("chat")
    sub.add_parser("grade")
    rc = sub.add_parser("record"); rc.add_argument("--league")
    sub.add_parser("picks")
    lg = sub.add_parser("log")
    for x in ("league", "event_id", "market", "side"):
        lg.add_argument(x)
    lg.add_argument("odds", type=float); lg.add_argument("--line", type=float); lg.add_argument("--units", type=float, default=1.0)
    args = p.parse_args(argv)
    cfg = load_config(args.config)

    from .db import DB
    from .model import Ratings, calibrate, evaluate, find_edges, slate, sync
    db = DB(cfg)
    day = date.fromisoformat(args.date) if getattr(args, "date", None) else None

    if args.cmd == "sync":
        for lg_ in args.leagues or ALL:
            sync(cfg, db, lg_, verbose=True)
    elif args.cmd == "edges":
        for lg_ in args.leagues or ALL:
            sync(cfg, db, lg_)
            print(f"\n=== {lg_.upper()} ===")
            print_edges(find_edges(cfg, db, lg_, day, args.min_ev))
    elif args.cmd == "slate":
        sync(cfg, db, args.league)
        R = Ratings(cfg, db, args.league)
        games = slate(cfg, db, args.league, day)
        cal = calibrate(R, games)
        print(f"calibration vs market: margin = {cal['m_a']:+.2f} + {cal['m_b']:.2f} x model, total {cal['t_c']:+.1f}")
        for g in games:
            if g["completed"]:
                print(f"  FINAL  {g['away']} {g['away_score']:g} @ {g['home']} {g['home_score']:g}")
                continue
            ev = evaluate(cfg, R, g, cal)
            pr = ev["projection"]
            best = ev["bets"][0] if ev["bets"] else None
            print(f"  {ev['game']:<55} line {str(ev['line']):<10} o/u {str(ev['total_line']):<6} "
                  f"model {fav(g, pr['home_margin']):<10} {pr['total']:5.1f}"
                  + (f"   best: {best['pick']} EV {best['ev_pct']:+.1f}%" if best else ""))
    elif args.cmd == "ratings":
        sync(cfg, db, args.league)
        R = Ratings(cfg, db, args.league)
        print(f"{args.league.upper()} power ratings  ({R.n_games} games, home edge {R.hca:.2f} pts)")
        for row in R.table(args.top):
            print(f"  {row['rank']:>3}. {row['team']:<38} {row['rating']:+6.1f}   off {row['off']:+5.1f}  def {row['def']:+5.1f}  ({row['games']} g)")
    elif args.cmd in ("ask", "chat"):
        from .agent import PicksAgent
        agent = PicksAgent(cfg)
        show = lambda n, a_: print(f"  · {n}({', '.join(f'{k}={v!r}' for k, v in a_.items())})", file=sys.stderr)  # noqa: E731
        if args.cmd == "ask":
            print(agent.ask(" ".join(args.question), on_tool=show))
        else:
            print("Picks agent - type 'exit' to quit. Bet responsibly: 1-800-GAMBLER.")
            while True:
                try:
                    q = input("\nyou> ").strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if q.lower() in ("exit", "quit"):
                    break
                if q:
                    print("\nagent> " + agent.ask(q, on_tool=show))
    elif args.cmd == "grade":
        from .tracker import grade
        for g in grade(cfg, db):
            print(f"  #{g['id']} {g['game']}  {g['pick']}  -> {g['result'].upper()} ({g['units']:+.2f}u)  final {g['final']}")
    elif args.cmd == "record":
        from .tracker import grade, record
        grade(cfg, db)
        print(json.dumps(record(db, args.league), indent=2))
    elif args.cmd == "picks":
        for x in db.picks(limit=50):
            print(f"  #{x['id']:<4} {x['status']:<7} {x['league']:<4} {x['game'] or x['event_id']:<45} {x['market']:<6} {x['side']:<5} "
                  f"{'' if x['line'] is None else x['line']:<6} {_fmt_odds(x['odds'])}  {x['units']}u  {x['result_units'] if x['result_units'] is not None else ''}")
    elif args.cmd == "log":
        from .agent import PicksAgent
        print(PicksAgent(cfg).t_log_pick(args.league, args.event_id, args.market, args.side, args.odds, args.units, args.line))


if __name__ == "__main__":
    main()
