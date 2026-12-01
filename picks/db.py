"""SQLite storage: cached game results (for ratings) and the picks ledger (for tracking ROI / CLV)."""
import json
import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA = """
create table if not exists games (
  league text, event_id text, date text, home_id text, away_id text, home text, away text,
  home_score real, away_score real, neutral int, completed int, odds text,
  primary key (league, event_id));
create table if not exists synced_days (league text, day text, primary key (league, day));
create table if not exists picks (
  id integer primary key autoincrement, created text, league text, event_id text, game text, game_date text,
  market text, side text, line real, odds real, units real, model_prob real, ev_pct real, rationale text,
  status text default 'pending', result_units real, close_line real, close_odds real, graded text);
"""


class DB:
    def __init__(self, cfg: dict):
        path = Path(cfg["storage"]["dir"]) / "picks.db"
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    # ------------------------------------------------------------ games
    def upsert_games(self, games: list[dict]):
        self.conn.executemany(
            # keep the last odds snapshot we saw: ESPN drops lines once a game is final (that snapshot ~= the close)
            "insert or replace into games values (?,?,?,?,?,?,?,?,?,?,?,"
            "coalesce(?, (select odds from games where league=? and event_id=?)))",
            [(g["league"], g["event_id"], g["date"], g["home_id"], g["away_id"], g["home"], g["away"],
              g["home_score"], g["away_score"], int(g["neutral"]), int(g["completed"]),
              json.dumps(g["odds"]) if g.get("odds") else None, g["league"], g["event_id"])
             for g in games])
        self.conn.commit()

    def mark_synced(self, league: str, day: str):
        self.conn.execute("insert or ignore into synced_days values (?,?)", (league, day))
        self.conn.commit()

    def synced(self, league: str) -> set[str]:
        return {r[0] for r in self.conn.execute("select day from synced_days where league=?", (league,))}

    def game(self, league: str, event_id: str) -> dict | None:
        r = self.conn.execute("select * from games where league=? and event_id=?", (league, str(event_id))).fetchone()
        if not r:
            return None
        g = dict(r)
        g["odds"] = json.loads(g["odds"]) if g["odds"] else None
        return g

    def completed_games(self, league: str, since_iso: str) -> list[dict]:
        rows = self.conn.execute(
            "select * from games where league=? and completed=1 and date>=? and home_score is not null order by date",
            (league, since_iso))
        return [dict(r) for r in rows]

    # ------------------------------------------------------------ picks
    def add_pick(self, p: dict) -> int:
        cur = self.conn.execute(
            "insert into picks (created, league, event_id, game, game_date, market, side, line, odds, units, "
            "model_prob, ev_pct, rationale) values (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (datetime.now().isoformat(timespec="seconds"), p["league"], p["event_id"], p.get("game"), p.get("game_date"),
             p["market"], p["side"], p.get("line"), p.get("odds"), p.get("units", 1.0), p.get("model_prob"),
             p.get("ev_pct"), p.get("rationale")))
        self.conn.commit()
        return cur.lastrowid

    def picks(self, status: str | None = None, league: str | None = None, limit: int = 500) -> list[dict]:
        q, a = "select * from picks where 1=1", []
        if status:
            q += " and status=?"; a.append(status)
        if league:
            q += " and league=?"; a.append(league)
        q += " order by id desc limit ?"; a.append(limit)
        return [dict(r) for r in self.conn.execute(q, a)]

    def grade_pick(self, pid: int, status: str, result_units: float, close_line, close_odds):
        self.conn.execute("update picks set status=?, result_units=?, close_line=?, close_odds=?, graded=? where id=?",
                          (status, result_units, close_line, close_odds, datetime.now().isoformat(timespec="seconds"), pid))
        self.conn.commit()

    def delete_pick(self, pid: int):
        self.conn.execute("delete from picks where id=?", (pid,))
        self.conn.commit()
