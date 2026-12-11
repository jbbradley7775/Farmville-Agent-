"""Refresh pipeline: fetch every source -> index docs -> store metrics -> detect changes -> brief -> alert."""
import csv
import json
import traceback
from datetime import datetime
from pathlib import Path

import requests

from . import sources as S
from .llm import LLM, LLMUnavailable
from .store import KnowledgeBase, MetricsDB


def _jobs(cfg, http, llm):
    src = cfg["sources"]
    ds = src.get("datasets", {})
    for p in src.get("pages", []):
        yield f"page {p['url']}", lambda p=p: S.fetch_page(http, cfg, p, llm)
    for p in src.get("pdfs", []):
        yield f"pdf {p['title']}", lambda p=p: S.fetch_pdf(http, cfg, p)
    for a in src.get("arcgis_experiences", []):
        yield f"arcgis {a['item_id']}", lambda a=a: S.fetch_arcgis_experience(http, cfg, a)
    for r in src.get("rss", []):
        yield f"rss {r['url'][:70]}", lambda r=r: S.fetch_rss(http, cfg, r)
    if ds.get("realtor_zip"):
        yield "realtor.com research (zip)", lambda: S.fetch_realtor(http, cfg, "zip")
    if ds.get("realtor_county"):
        yield "realtor.com research (county)", lambda: S.fetch_realtor(http, cfg, "county")
    if ds.get("realtor_metro"):
        yield "realtor.com research (metro)", lambda: S.fetch_realtor(http, cfg, "metro")
    if ds.get("zillow_zhvi_zip"):
        yield "zillow zhvi", lambda: S.fetch_zillow_zhvi(http, cfg)
    if ds.get("zillow_zhvi_metro"):
        yield "zillow zhvi (metro)", lambda: S.fetch_zillow_zhvi(http, cfg, "metro")
    if ds.get("zillow_zhvi_county"):
        yield "zillow zhvi (county)", lambda: S.fetch_zillow_zhvi(http, cfg, "county")
    if ds.get("fred_mortgage"):
        yield "fred mortgage30", lambda: S.fetch_fred(http, cfg)
    for sid in ds.get("fred_series", []):      # extra FRED series, e.g. 15-yr rate, a metro house-price index
        yield f"fred {sid}", lambda sid=sid: S.fetch_fred(http, cfg, sid)
    if ds.get("listing_csv"):
        yield "listing imports (csv)", lambda: S.fetch_listing_csv(cfg)
    if ds.get("census_acs"):
        yield "census acs", lambda: S.fetch_census(http, cfg)
    if ds.get("redfin_city_tracker"):
        yield "redfin data center", lambda: S.fetch_redfin_tracker(http, cfg)
    if S.hasdata_ready():
        yield "hasdata google-news", lambda: S.fetch_hasdata_news(cfg)
        yield "hasdata redfin listings", lambda: S.fetch_hasdata_listings(cfg)


def detect_metric_moves(db: MetricsDB, threshold: float, only_sources: set | None = None):
    moves = []
    for source, geo, name in db.series_keys():
        if only_sources and source not in only_sources:
            continue
        rows = db.latest_two(source, geo, name)
        if len(rows) < 2 or not rows[1][1]:
            continue
        (p1, v1, unit), (p0, v0, _) = rows
        if unit in ("pct", "ratio"):          # rates move in points, not percent-of-percent
            delta = (v1 - v0) * (100 if unit == "ratio" and abs(v1) <= 2 else 1)
            label, hit = "pts", abs(delta) >= threshold / 2
        else:
            delta = (v1 - v0) / abs(v0) * 100
            label, hit = "%", abs(delta) >= threshold
        if hit:
            moves.append({"source": source, "geo": geo, "name": name, "from": (p0, v0), "to": (p1, v1),
                          "pct": delta, "label": label, "unit": unit})
    return sorted(moves, key=lambda m: -abs(m["pct"]))


def _index_bulk(kb: KnowledgeBase, db: MetricsDB, docs: list[dict], stats: dict):
    status = kb.add_documents(docs)
    titles = {d["url"]: d["title"] for d in docs}
    new = [u for u, s in status.items() if s == "new"]
    changed = [u for u, s in status.items() if s == "changed"]
    stats["docs_new"] += len(new)
    stats["docs_changed"] += len(changed)
    tag = docs[0]["tag"]
    if changed:        # changed parcel/owner/zoning text is a real signal; list a few, never one event per record
        db.add_event("gis_changed", tag, f"{len(changed)} GIS record(s) changed",
                     "; ".join(titles[u] for u in changed[:10]) + (" ..." if len(changed) > 10 else ""))
    if new and not changed and len(new) < len(status):
        db.add_event("gis_new", tag, f"{len(new)} new GIS record(s)", "; ".join(titles[u] for u in new[:10]))
    elif new and len(new) == len(status):
        db.add_event("gis_indexed", tag, f"{len(new)} GIS records indexed for the first time")


def refresh(cfg: dict, only: str | None = None, verbose: bool = True) -> dict:
    db = MetricsDB(cfg)
    kb = KnowledgeBase(cfg, db)
    llm = LLM(cfg)
    http = S.Http(cfg)
    stats = {"docs_new": 0, "docs_changed": 0, "metrics": 0, "errors": [], "touched_sources": set()}
    log = print if verbose else (lambda *a, **k: None)

    for label, job in _jobs(cfg, http, llm if llm.available() else None):
        if only and only.lower() not in label.lower():
            continue
        try:
            docs, metrics = job()
            bulk = [d for d in docs if d.get("bulk")]
            if bulk:                      # e.g. thousands of GIS parcels: index in batches, log one summary event
                _index_bulk(kb, db, bulk, stats)
            for d in (d for d in docs if not d.get("bulk")):
                status = kb.add_document(d)
                if status == "new":
                    stats["docs_new"] += 1
                    if d["tag"].startswith("news") or d["tag"] == "listing":
                        db.add_event("new_item", d["tag"], d["title"], d.get("published", ""), d["url"])
                elif status == "changed":
                    stats["docs_changed"] += 1
                    db.add_event("page_changed", d["tag"], f"Page updated: {d['title']}", "", d["url"])
            n = db.upsert_metrics(metrics)
            stats["metrics"] += n
            stats["touched_sources"].update(m["source"] for m in metrics)
            log(f"  ok   {label}: {len(docs)} docs, {n} metric points")
        except Exception as e:  # noqa: BLE001
            stats["errors"].append(f"{label}: {e}")
            log(f"  FAIL {label}: {str(e)[:160]}")
            if verbose and cfg.get("_debug"):
                traceback.print_exc()

    moves = detect_metric_moves(db, cfg["alerts"]["pct_change_threshold"], stats["touched_sources"]) if stats["touched_sources"] else []
    for m in moves[:30]:
        db.add_event("metric_move", m["source"], f"{m['name']} ({m['geo']}) {m['pct']:+.1f}{m['label']}",
                     f"{m['from'][0]}: {m['from'][1]:,.2f} -> {m['to'][0]}: {m['to'][1]:,.2f} {m['unit']}")
    stats["moves"] = moves
    stats["touched_sources"] = sorted(stats["touched_sources"])
    db.log_run(json.dumps({k: v for k, v in stats.items() if k != "moves"}, default=str))
    log(f"Done: {stats['docs_new']} new docs, {stats['docs_changed']} changed pages, {stats['metrics']} metric points, "
        f"{len(moves)} notable moves, {len(stats['errors'])} source errors. Vector store holds {kb.vs.count()} chunks.")
    return stats


# --------------------------------------------------------------------------- briefing
_BRIEF_RULES = ("Write tight, factual briefings for a CRE professional. Cite the source and period for every number. "
                "Point out conflicting figures between sources instead of averaging them. Never invent numbers.")
BRIEF_SYSTEM = ("You are a commercial and residential real-estate market analyst covering Farmville, Virginia "
                "(Town of Farmville, ZIP 23901, Prince Edward County). " + _BRIEF_RULES)


def _market_names(cfg: dict):
    """(short name, system prompt, search query) for briefings. Farmville defaults keep the original wording; another market
    sets market.short_name, market.brief_blurb and market.brief_query in its config."""
    m = cfg["market"]
    short = m.get("short_name", "Farmville")
    if "brief_blurb" not in m:
        return short, BRIEF_SYSTEM, "Farmville Virginia housing market trend development rezoning data center news"
    return (short, f"You are a commercial and residential real-estate market analyst covering {m['brief_blurb']}. " + _BRIEF_RULES,
            m.get("brief_query", f"{short} housing market commercial development news"))


def _days_since_last_briefing(out_dir: Path) -> int:
    """A briefing every weekday should cover what changed since the previous one (Monday covers the weekend)."""
    today = datetime.now().date()
    past = []
    for f in out_dir.glob("briefing-*.md"):
        try:
            d = datetime.strptime(f.stem[len("briefing-"):], "%Y-%m-%d").date()
        except ValueError:
            continue
        if d < today:
            past.append(d)
    return max(1, min(7, (today - max(past)).days)) if past else 7


def build_briefing(cfg: dict, days: int | None = None) -> Path:
    db = MetricsDB(cfg)
    kb = KnowledgeBase(cfg, db)
    out_dir = Path(cfg["storage"]["dir"]) / "briefings"
    out_dir.mkdir(exist_ok=True)
    days = days or _days_since_last_briefing(out_dir)
    events = db.recent_events(days + 0.1)       # a little slack so a slightly earlier previous run is not missed
    key = ["median_sale_price", "median_listing_price", "median_days_on_market", "active_listing_count",
           "home_value_index", "sale_to_list", "homes_sold", "mortgage30us", "price_reduced_count"]
    snapshot = []
    if "brief_blurb" in cfg["market"]:      # many places and series: the latest two points of each series, not an alphabetical slice
        for source, geo, name in db.series_keys():
            if name in key:
                for period, value, unit in db.latest_two(source, geo, name):
                    snapshot.append({"source": source, "geo": geo, "name": name, "period": period, "value": value, "unit": unit})
    else:
        for k in key:
            snapshot += db.history(k, limit=6)
    short, brief_system, brief_query = _market_names(cfg)
    context = kb.search(brief_query, k=10)
    path = out_dir / f"briefing-{datetime.now():%Y-%m-%d}.md"
    llm = LLM(cfg)
    prompt = (f"Write the {short} market briefing for {datetime.now():%B %d, %Y}, covering the last {days} day(s). Sections: "
              "1) Headline takeaways (3-5 bullets) 2) Residential market metrics with direction of change "
              "3) Commercial / development pipeline & local news 4) Rates & macro 5) What changed since last run "
              "6) Watch list. Keep it under 700 words.\n\n"
              f"RECENT EVENTS (last {days} days):\n{json.dumps(events[:60], indent=1)}\n\n"
              f"METRIC SNAPSHOT:\n{json.dumps(snapshot, indent=1)}\n\n"
              "RETRIEVED CONTEXT:\n" + "\n---\n".join(c["text"][:1500] for c in context))
    try:
        body = llm.complete(brief_system, prompt, max_tokens=2500)
    except (LLMUnavailable, RuntimeError) as e:       # no key, model server down, or the model call failed: still write the raw summary
        msg = str(e)
        reason = "No LLM key configured" if "No credentials" in msg else f"Model call failed: {msg[:200]}"
        body = _template_briefing(events, snapshot, reason)
    path.write_text(f"# {cfg['market'].get('name', 'Farmville, VA')} Market Briefing - {datetime.now():%B %d, %Y}\n\n{body}\n")
    kb.add_document({"url": f"briefing://{path.name}", "title": path.stem, "text": body, "source": "briefing",
                     "tag": "briefing", "published": datetime.now().strftime("%Y-%m-%d")})
    return path


def _template_briefing(events, snapshot, reason="No LLM key configured"):
    lines = [f"_({reason} - raw summary.)_", "", "## Metric snapshot", "",
             "| Source | Geo | Metric | Period | Value |", "|---|---|---|---|---|"]
    lines += [f"| {r['source']} | {r['geo']} | {r['name']} | {r['period']} | {r['value']:,.2f} {r['unit']} |" for r in snapshot]
    lines += ["", "## Recent events", ""]
    lines += [f"- **{e['kind']}** [{e['source']}] {e['title']} {e['detail']} {e['url']}" for e in events[:40]] or ["- none"]
    return "\n".join(lines)


def send_alert(cfg: dict, stats: dict):
    url = cfg["alerts"].get("webhook_url")
    if not url or not (stats.get("moves") or stats.get("docs_changed")):
        return
    txt = f"*{cfg['market'].get('short_name', 'Farmville')} market agent*: " + "; ".join(
        f"{m['name']} {m['pct']:+.1f}{m['label']} ({m['source']})" for m in stats["moves"][:8])
    if stats.get("docs_changed"):
        txt += f" | {stats['docs_changed']} watched pages changed"
    try:
        requests.post(url, json={"text": txt, "content": txt}, timeout=20)
    except Exception as e:  # noqa: BLE001
        print(f"[warn] webhook failed: {e}")


# --------------------------------------------------------------------------- seed
def load_seed(cfg: dict, seed_dir: str) -> None:
    db = MetricsDB(cfg)
    kb = KnowledgeBase(cfg, db)
    seed = Path(seed_dir)
    for md in sorted(seed.glob("*.md")):
        text = md.read_text()
        first = text.splitlines()[0].lstrip("# ").strip()
        url = f"seed://{md.name}"  # distinct from the live URL so a live refresh never overwrites the seed snapshot
        tag = next((ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.lower().startswith("tag:")), "seed")
        st = kb.add_document({"url": url, "title": first, "text": text, "source": "seed", "tag": tag, "published": "2026-11-03"})
        print(f"  {st:9} {md.name}")
    mfile = seed / "metrics.csv"
    if mfile.exists():
        rows = list(csv.DictReader(mfile.open()))
        n = db.upsert_metrics(rows)
        print(f"  loaded {n} seed metric points")
        for m in detect_metric_moves(db, cfg["alerts"]["pct_change_threshold"], {r["source"] for r in rows}):
            db.add_event("metric_move", m["source"], f"{m['name']} ({m['geo']}) {m['pct']:+.1f}{m['label']}",
                         f"{m['from'][0]}: {m['from'][1]:,.2f} -> {m['to'][0]}: {m['to'][1]:,.2f} {m['unit']}")
