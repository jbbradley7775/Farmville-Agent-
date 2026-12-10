"""The conversational agent: an LLM with tools over the vector DB, the metrics DB, and the live web."""
import inspect
import json
from datetime import datetime

from . import sources as S
from .llm import LLM
from .pipeline import refresh
from .store import KnowledgeBase, MetricsDB

_FALLBACK_SYSTEM = """You are the Farmville Market Agent - a real-estate market analyst dedicated to Farmville, Virginia
(Town of Farmville, ZIP 23901, Prince Edward County), covering residential and commercial real estate,
land/development, zoning and GIS, local economic development (e.g. HIT Park / AVAIO data center, The Manor
Development), and rates/macro drivers. Today is {today}.

How to work:
- Use search_knowledge first for anything about Farmville; use metric_history for numbers and trends.
- Use recent_changes when asked "what's new / what changed".
- For parcels, zoning, acreage, owners, districts, utilities or distances use gis_query: it measures on the Town's GIS
  layers, so its numbers are exact. search_knowledge (tag gis_parcel or gis_summary) finds parcels by meaning when the
  question is vague; each hit names a parcel number you can then look up with gis_query. Town GIS is not a legal survey.
- If the knowledge base is thin or stale for the question, use fetch_url or web_news, then answer.
- Use refresh_data only if the user asks to update data or the newest data point is clearly stale.
- Cite source + period (month/date) for every figure, and include the URL when you have it.
- Sources disagree often (Redfin vs Realtor.com vs Zillow; median vs average). Say so and explain the definitional
  difference rather than blending numbers. Small-town samples are tiny: ~15-25 sales/month, so flag noise.
- Never invent numbers. If you don't have it, say what source would have it.
"""



def system_prompt(root: str | None = None) -> str:
    """The system prompt lives in prompts/system_prompt.md so it can be edited on GitHub without touching code."""
    from pathlib import Path
    f = Path(root or Path(__file__).resolve().parent.parent) / "prompts" / "system_prompt.md"
    text = f.read_text(encoding="utf-8") if f.exists() else _FALLBACK_SYSTEM
    return text.replace("{today}", datetime.now().strftime("%A, %B %d, %Y"))


TOOLS = [
    {"name": "search_knowledge", "description": "Semantic search over indexed Farmville pages, news, GIS info, listings and past briefings.",
     "parameters": {"type": "object", "properties": {
         "query": {"type": "string"}, "k": {"type": "integer", "default": 6},
         "tag": {"type": "string", "description": "optional filter: town_gis, gis_parcel, gis_summary, town_planning, town_meetings, redfin, realtor, news, news_local, listing, briefing"}},
         "required": ["query"]}},
    {"name": "metric_history", "description": "Time series from the metrics DB. name is a substring, e.g. 'median_listing_price', 'days_on_market', 'home_value_index', 'mortgage30us', 'gis_feature_count'. Call list_metrics if unsure.",
     "parameters": {"type": "object", "properties": {
         "name": {"type": "string"}, "geo": {"type": "string"}, "source": {"type": "string"}, "limit": {"type": "integer", "default": 24}},
         "required": ["name"]}},
    {"name": "list_metrics", "description": "List every metric series available (source, geo, name, latest period, #points).",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "recent_changes", "description": "Change log: new articles/listings, watched pages that changed, and metrics that moved past the alert threshold.",
     "parameters": {"type": "object", "properties": {"days": {"type": "integer", "default": 14}}}},
    {"name": "gis_query", "description": "Exact spatial lookup on the Town of Farmville GIS parcels (acres, zoning, land use, owner, inside a district, vacant or built, distance, nearest water/sewer main). Filters combine with AND. Example: large vacant commercial parcels within 1 mile of downtown: {zoning: 'B2,B3', min_acres: 5, vacant: true, near: 'downtown', within_miles: 1, sort_by: 'distance'}. Returns source and download date; cite them.",
     "parameters": {"type": "object", "properties": {
         "zoning": {"type": "string", "description": "zone code or comma list, e.g. 'B2' or 'B2,B3'"},
         "use": {"type": "string", "description": "land-use text, e.g. 'commercial'"},
         "min_acres": {"type": "number"}, "max_acres": {"type": "number"},
         "owner_contains": {"type": "string"}, "address_contains": {"type": "string"}, "parcel_num": {"type": "string"},
         "in_district": {"type": "string", "enum": ["Historic District", "Enterprise Tourism Zone", "Main Street District"]},
         "vacant": {"type": "boolean", "description": "true = no mapped building footprint on the parcel"},
         "out_of_town_owner": {"type": "boolean", "description": "true = owner's mailing address is not in Farmville"},
         "near": {"type": "string", "description": "place to measure from: 'downtown', a parcel number, or a Farmville street address"},
         "within_miles": {"type": "number", "description": "needs near"},
         "max_water_ft": {"type": "number", "description": "nearest Town water main at most this many feet away"},
         "max_sewer_ft": {"type": "number", "description": "nearest Town sewer main at most this many feet away"},
         "sort_by": {"type": "string", "enum": ["acres", "distance"], "default": "acres"},
         "limit": {"type": "integer", "default": 15}}}},
    {"name": "fetch_url", "description": "Fetch a live web page, return its text, and add it to the knowledge base.",
     "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
    {"name": "web_news", "description": "Live news search (HasData Google News if configured, else Google News RSS). Results are indexed.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "refresh_data", "description": "Re-pull all configured sources (or those whose label contains `only`). Slow.",
     "parameters": {"type": "object", "properties": {"only": {"type": "string"}}}},
]

TOOLS_BY_NAME = {t["name"]: t for t in TOOLS}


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
        fn = getattr(self, f"t_{name}", None)
        if fn is None:
            return f"ERROR: there is no tool called '{name}'. Tools: {', '.join(t['name'] for t in TOOLS)}"
        try:
            params = inspect.signature(fn).parameters
            if not any(p.kind == p.VAR_KEYWORD for p in params.values()):
                args = {k: v for k, v in args.items() if k in params}      # small models add arguments a tool does not take
            return fn(**args)
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    def t_search_knowledge(self, query, k=6, tag=None):
        hits = self.kb.search(query, k=int(k), tag=tag or None)
        return json.dumps([{"score": round(h["score"], 3), "url": h["meta"].get("url"), "title": h["meta"].get("title"),
                            "fetched": h["meta"].get("fetched_at"), "text": h["text"][:1800]} for h in hits], indent=1)

    def t_metric_history(self, name, geo=None, source=None, limit=24):
        """Time series for a metric. If the geo or source filter matches nothing (a model guessed 'Farmville, Virginia' for
        'Farmville, VA'), relax the filters one at a time and say so; if nothing matches, list what exists."""
        limit = int(limit)
        tried = set()
        for g, src in ((geo, source), (geo, None), (None, source), (None, None)):
            if (g, src) in tried:
                continue
            tried.add((g, src))
            rows = self.db.history(name, g, src, limit)
            if rows:
                if (g, src) == (geo, source):
                    return json.dumps(rows, indent=1)
                return json.dumps({"note": f"No exact match for geo={geo!r}, source={source!r}; showing every series whose name "
                                           f"contains {name!r}. Read the geo and source fields of each row.", "rows": rows}, indent=1)
        return f"No metric series has a name containing {name!r}. Series that exist (source | geo | name | latest | points):\n{self.t_list_metrics()}"

    def t_list_metrics(self):
        return "\n".join(f"{s} | {g} | {n} | latest {p} | {c} pts" for s, g, n, p, c in self.db.catalog()) or "(no metrics yet - run refresh)"

    def t_recent_changes(self, days=14):
        return json.dumps(self.db.recent_events(int(days)), indent=1)

    def t_gis_query(self, **kw):
        if not hasattr(self, "_gis"):
            from .gis import GisData
            self._gis = GisData.load(self.cfg)
        if self._gis is None:
            return "No GIS layers downloaded yet (or shapely is missing). Run: python -m fmv refresh --only arcgis"
        allowed = {p for p in TOOLS_BY_NAME["gis_query"]["parameters"]["properties"]}
        bad = sorted(set(kw) - allowed)
        if bad:
            return f"ERROR: unknown gis_query filter(s) {bad}. Valid filters: {sorted(allowed)}"
        return json.dumps(self._gis.query(**kw), indent=1)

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
    def ask_messages(self, messages: list, on_tool=None) -> str:
        """Answer from an OpenAI-style message list (what OpenWebUI sends). The caller owns the conversation."""
        def text(m):
            c = m.get("content")
            return c if isinstance(c, str) else "".join(p.get("text", "") for p in (c or []) if isinstance(p, dict))
        turns = [{"role": m["role"], "content": text(m)} for m in messages if m.get("role") in ("user", "assistant") and text(m).strip()]
        if not turns or turns[-1]["role"] != "user":
            raise ValueError("the last message must come from the user")
        question, history = turns[-1]["content"], turns[:-1][-12:]
        while history and history[0]["role"] == "assistant":
            history.pop(0)
        if question.lstrip().startswith("### Task:"):      # OpenWebUI housekeeping (chat titles, tags): no tools needed
            return self.llm.complete("You are a helpful assistant.", question, max_tokens=300)
        return self.llm.run_tools(system_prompt(self.cfg.get("_root")), question,
                                  TOOLS, self.execute, max_steps=10, history=history, on_tool=on_tool)

    def ask(self, question: str, on_tool=None) -> str:
        reply = self.llm.run_tools(system_prompt(self.cfg.get("_root")), question,
                                   TOOLS, self.execute, max_steps=10, history=self.history, on_tool=on_tool)
        self.history += [{"role": "user", "content": question}, {"role": "assistant", "content": reply}]
        self.history = self.history[-12:]
        return reply
