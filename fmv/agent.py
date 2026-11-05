"""The conversational agent: an LLM with tools over the vector DB, the metrics DB, and the live web."""
import json
from datetime import datetime

from . import sources as S
from .llm import LLM
from .pipeline import refresh
from .store import KnowledgeBase, MetricsDB

SYSTEM = """You are the Farmville Market Agent - a real-estate market analyst dedicated to Farmville, Virginia
(Town of Farmville, ZIP 23901, Prince Edward County), covering residential and commercial real estate,
land/development, zoning and GIS, local economic development (e.g. HIT Park / AVAIO data center, The Manor
Development), and rates/macro drivers. Today is {today}.

How to work:
- Use search_knowledge first for anything about Farmville; use metric_history for numbers and trends.
- Use recent_changes when asked "what's new / what changed".
- If the knowledge base is thin or stale for the question, use fetch_url or web_news, then answer.
- Use refresh_data only if the user asks to update data or the newest data point is clearly stale.
- Cite source + period (month/date) for every figure, and include the URL when you have it.
- Sources disagree often (Redfin vs Realtor.com vs Zillow; median vs average). Say so and explain the definitional
  difference rather than blending numbers. Small-town samples are tiny: ~15-25 sales/month, so flag noise.
- Never invent numbers. If you don't have it, say what source would have it.
"""

TOOLS = [
    {"name": "search_knowledge", "description": "Semantic search over indexed Farmville pages, news, GIS info, listings and past briefings.",
     "parameters": {"type": "object", "properties": {
         "query": {"type": "string"}, "k": {"type": "integer", "default": 6},
         "tag": {"type": "string", "description": "optional filter: town_gis, town_planning, town_meetings, redfin, realtor, news, news_local, listing, briefing"}},
         "required": ["query"]}},
    {"name": "metric_history", "description": "Time series from the metrics DB. name is a substring, e.g. 'median_listing_price', 'days_on_market', 'home_value_index', 'mortgage30us', 'gis_feature_count'. Call list_metrics if unsure.",
     "parameters": {"type": "object", "properties": {
         "name": {"type": "string"}, "geo": {"type": "string"}, "source": {"type": "string"}, "limit": {"type": "integer", "default": 24}},
         "required": ["name"]}},
    {"name": "list_metrics", "description": "List every metric series available (source, geo, name, latest period, #points).",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "recent_changes", "description": "Change log: new articles/listings, watched pages that changed, and metrics that moved past the alert threshold.",
     "parameters": {"type": "object", "properties": {"days": {"type": "integer", "default": 14}}}},
    {"name": "fetch_url", "description": "Fetch a live web page, return its text, and add it to the knowledge base.",
     "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
    {"name": "web_news", "description": "Live news search (HasData Google News if configured, else Google News RSS). Results are indexed.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "refresh_data", "description": "Re-pull all configured sources (or those whose label contains `only`). Slow.",
     "parameters": {"type": "object", "properties": {"only": {"type": "string"}}}},
]


class MarketAgent:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.db = MetricsDB(cfg)
        self.kb = KnowledgeBase(cfg, self.db)
        self.llm = LLM(cfg)
        self.http = S.Http(cfg)
        self.history: list = []

    # ---------------------------------------------------------------- tools
    def execute(self, name: str, args: dict) -> str:
        try:
            return getattr(self, f"t_{name}")(**args)
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    def t_search_knowledge(self, query, k=6, tag=None):
        hits = self.kb.search(query, k=int(k), tag=tag or None)
        return json.dumps([{"score": round(h["score"], 3), "url": h["meta"].get("url"), "title": h["meta"].get("title"),
                            "fetched": h["meta"].get("fetched_at"), "text": h["text"][:1800]} for h in hits], indent=1)

    def t_metric_history(self, name, geo=None, source=None, limit=24):
        return json.dumps(self.db.history(name, geo, source, int(limit)), indent=1) or "[]"

    def t_list_metrics(self):
        return "\n".join(f"{s} | {g} | {n} | latest {p} | {c} pts" for s, g, n, p, c in self.db.catalog()) or "(no metrics yet - run refresh)"

    def t_recent_changes(self, days=14):
        return json.dumps(self.db.recent_events(int(days)), indent=1)

    def t_fetch_url(self, url):
        docs, metrics = S.fetch_page(self.http, self.cfg, {"url": url, "tag": "adhoc"}, None)
        for d in docs:
            self.kb.add_document(d)
        return docs[0]["text"][:15000] if docs else "(empty)"

    def t_web_news(self, query):
        if S.hasdata_ready():
            self.cfg["sources"]["hasdata"]["news_queries"] = [query]
            docs, _ = S.fetch_hasdata_news(self.cfg)
        else:
            from urllib.parse import quote_plus
            docs, _ = S.fetch_rss(self.http, self.cfg, {"url": f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-US&gl=US&ceid=US:en", "tag": "news"})
        for d in docs:
            self.kb.add_document(d)
        return json.dumps([{"title": d["title"], "url": d["url"], "published": d["published"], "text": d["text"][:400]} for d in docs[:15]], indent=1)

    def t_refresh_data(self, only=None):
        st = refresh(self.cfg, only=only, verbose=False)
        return json.dumps({k: v for k, v in st.items() if k != "moves"} | {"top_moves": st["moves"][:10]}, default=str)

    # ---------------------------------------------------------------- chat
    def ask(self, question: str, on_tool=None) -> str:
        reply = self.llm.run_tools(SYSTEM.format(today=datetime.now().strftime("%A, %B %d, %Y")), question,
                                   TOOLS, self.execute, max_steps=10, history=self.history, on_tool=on_tool)
        self.history += [{"role": "user", "content": question}, {"role": "assistant", "content": reply}]
        self.history = self.history[-12:]
        return reply
