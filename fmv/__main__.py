"""CLI:  python -m fmv <command>

  seed                 load the starter knowledge pulled on 2026-11-03 (run once)
  refresh [--only X]   pull every source, index, detect changes, alert
  brief [--days N]     write a market briefing to data/briefings/
  daily                refresh + brief + webhook alert (use this in cron / GitHub Actions)
  ask "question"       one-shot question to the agent
  chat                 interactive session
  serve [--port N]     OpenAI-compatible chat endpoint for OpenWebUI (see docker-compose.yml)
  status               what's in the knowledge base and metrics DB
  search "query"       raw vector search (no LLM needed)
"""
import argparse
import sys
from pathlib import Path

from .config import load_config


def main(argv=None):
    p = argparse.ArgumentParser(prog="fmv", description="Farmville, VA market-intelligence agent")
    p.add_argument("--config", default=None)
    p.add_argument("--debug", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed")
    r = sub.add_parser("refresh"); r.add_argument("--only")
    b = sub.add_parser("brief"); b.add_argument("--days", type=int, default=7)
    sub.add_parser("daily")
    a = sub.add_parser("ask"); a.add_argument("question", nargs="+")
    sub.add_parser("chat")
    sv = sub.add_parser("serve"); sv.add_argument("--host", default="127.0.0.1"); sv.add_argument("--port", type=int, default=8000)
    sub.add_parser("status")
    s = sub.add_parser("search"); s.add_argument("query", nargs="+"); s.add_argument("-k", type=int, default=5)
    args = p.parse_args(argv)

    cfg = load_config(args.config)
    cfg["_debug"] = args.debug

    if args.cmd == "seed":
        from .pipeline import load_seed
        load_seed(cfg, str(Path(cfg["_root"]) / "seed"))
    elif args.cmd == "refresh":
        from .pipeline import refresh, send_alert
        send_alert(cfg, refresh(cfg, only=args.only))
    elif args.cmd == "brief":
        from .pipeline import build_briefing
        print(f"Briefing written to {build_briefing(cfg, args.days)}")
    elif args.cmd == "daily":
        from .pipeline import build_briefing, refresh, send_alert
        st = refresh(cfg)
        send_alert(cfg, st)
        print(f"Briefing written to {build_briefing(cfg)}")
    elif args.cmd in ("ask", "chat"):
        from .agent import MarketAgent
        agent = MarketAgent(cfg)
        show = lambda n, a: print(f"  · {n}({', '.join(f'{k}={v!r}' for k, v in a.items())})", file=sys.stderr)  # noqa: E731
        from .llm import LLMUnavailable

        def answer(q):
            try:
                return agent.ask(q, on_tool=show)
            except (LLMUnavailable, RuntimeError) as e:       # model missing, server down, or the call failed
                return f"(no answer: {e})"
        if args.cmd == "ask":
            print(answer(" ".join(args.question)))
        else:
            print(f"{cfg['market'].get('short_name', 'Farmville')} Market Agent - type 'exit' to quit.")
            while True:
                try:
                    q = input("\nyou> ").strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if q.lower() in ("exit", "quit"):
                    break
                if q:
                    print("\nagent> " + answer(q))
    elif args.cmd == "serve":
        from .server import serve
        serve(cfg, args.host, args.port)
    elif args.cmd == "status":
        from .store import KnowledgeBase, MetricsDB
        db = MetricsDB(cfg); kb = KnowledgeBase(cfg, db)
        print(f"Vector chunks: {kb.vs.count()}  |  pages tracked: {db.conn.execute('select count(*) from pages').fetchone()[0]}")
        print("Metric series:")
        for s_, g, n, per, c in db.catalog():
            print(f"  {s_:18} {g:24} {n:40} latest {per}  ({c} pts)")
        print("Recent events:")
        for e in db.recent_events(14, 15):
            print(f"  {e['ts']} {e['kind']:12} {e['title'][:90]}")
    elif args.cmd == "search":
        from .store import KnowledgeBase, MetricsDB
        kb = KnowledgeBase(cfg, MetricsDB(cfg))
        for h in kb.search(" ".join(args.query), k=args.k):
            print(f"\n[{h['score']:.3f}] {h['meta'].get('title')}  <{h['meta'].get('url')}>\n{h['text'][:500]}")


if __name__ == "__main__":
    main()
