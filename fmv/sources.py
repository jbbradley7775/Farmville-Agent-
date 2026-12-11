"""Data sources. Every fetcher returns (docs, metrics):
  docs    -> [{url, title, text, source, tag, published}]           (go to the vector DB)
  metrics -> [{source, geo, name, period, value, unit}]              (go to the SQLite time-series DB)
Fetchers never raise; failures are reported in the run log so one dead source doesn't stop the rest."""
import csv
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import zlib
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

import requests
from bs4 import BeautifulSoup

from .llm import LLM, LLMUnavailable, extract_json


class Http:
    def __init__(self, cfg):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": cfg["http"]["user_agent"],
                               "Accept-Language": "en-US,en;q=0.9"})
        self.timeout = cfg["http"].get("timeout", 40)

    def get(self, url, retries=1, timeout=None, **kw):
        """GET with retries on timeouts, dropped connections and 502/503/504, waiting 2 s, then 6 s, between tries.
        4xx answers (403, 405, 429) mean the site is blocking us, so they are never retried."""
        for attempt in range(retries + 1):
            last = attempt == retries
            try:
                r = self.s.get(url, timeout=timeout or self.timeout, **kw)
            except (requests.Timeout, requests.ConnectionError):
                if last:
                    raise
            else:
                if r.status_code not in (502, 503, 504) or last:
                    r.raise_for_status()
                    return r
            time.sleep(2 * 3 ** attempt)


# --------------------------------------------------------------------------- HasData (optional, paid)
def hasdata_ready() -> bool:
    return bool(os.environ.get("HASDATA_API_KEY")) and shutil.which("hasdata") is not None


def hasdata(cmd: str, *args: str) -> dict | str | None:
    """Run a HasData CLI command and return parsed JSON (or text). None on failure."""
    if not hasdata_ready():
        return None
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "out")
        try:
            subprocess.run(["hasdata", cmd, *args, "-o", out], check=True, capture_output=True, timeout=180)
            raw = open(out, encoding="utf-8", errors="ignore").read()
        except Exception as e:  # noqa: BLE001
            print(f"[hasdata] {cmd} failed: {e}")
            return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


# --------------------------------------------------------------------------- web pages
def html_to_text(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.string or "").strip() if soup.title else ""
    for t in soup(["script", "style", "noscript", "svg", "iframe", "form", "title"]):
        t.decompose()
    for a in soup.find_all("a", href=True):   # keep link targets - the GIS page is mostly links
        txt = a.get_text(" ", strip=True)
        if txt and a["href"].startswith("http"):
            a.replace_with(f"{txt} <{a['href']}>")
    lines = [ln.strip() for ln in soup.get_text("\n").splitlines()]
    text = "\n".join(ln for ln in lines if ln and len(ln) > 1)
    return title, re.sub(r"\n{3,}", "\n\n", text)


def fetch_page(http: Http, cfg: dict, item: dict, llm: LLM | None):
    url, tag = item["url"], item.get("tag", "web")
    text, title, via = "", "", "direct"
    try:
        r = http.get(url)
        title, text = html_to_text(r.text)
    except Exception as e:  # noqa: BLE001
        err = str(e)
        if cfg["sources"].get("hasdata", {}).get("scrape_fallback") and hasdata_ready():
            md = hasdata("web-scraping", "--url", url, "--output-format", "markdown",
                         "--proxy-type", "residential", "--proxy-country", "US")
            if isinstance(md, dict):
                md = md.get("markdown") or json.dumps(md)
            if md:
                text, title, via = md, url, "hasdata"
        if not text:
            raise RuntimeError(f"{url}: {err} (set HASDATA_API_KEY + install hasdata CLI for blocked sites)")
    doc = {"url": url, "title": title or url, "text": text, "source": f"page:{via}", "tag": tag,
           "published": datetime.now().strftime("%Y-%m-%d")}
    metrics = extract_metrics_llm(llm, cfg, text, tag) if item.get("extract_metrics") and llm else []
    return [doc], metrics


METRIC_PROMPT = """Extract every quantitative housing-market metric from the page text below for {market}.
Return ONLY a JSON array of objects: {{"name": snake_case metric name (e.g. median_sale_price, homes_sold,
median_days_on_market, sale_to_list_ratio, pct_sold_above_list, median_price_per_sqft, median_listing_price,
active_listings, compete_score, yoy_median_sale_price_pct), "period": "YYYY-MM" the data refers to,
"value": number (no $ or %, ratios as percent e.g. 99.5), "unit": "usd"|"pct"|"days"|"count"|"score"}}.
Only include numbers explicitly stated. No commentary.

PAGE TEXT:
{text}"""


def extract_metrics_llm(llm: LLM, cfg: dict, text: str, tag: str):
    try:
        reply = llm.complete("You extract structured data precisely.",
                             METRIC_PROMPT.format(market=cfg["market"]["name"], text=text[:30000]), max_tokens=2500)
    except LLMUnavailable:
        return []
    except Exception as e:  # noqa: BLE001
        print(f"[warn] metric extraction failed for {tag}: {e}")
        return []
    rows = extract_json(reply) or []
    return [{"source": tag, "geo": cfg["market"]["name"], "name": r.get("name"), "period": r.get("period"),
             "value": r.get("value"), "unit": r.get("unit", "")} for r in rows if isinstance(r, dict) and r.get("name")]


def _pdf_text(data: bytes) -> str:
    """Text of every page. A page that cannot be read is skipped instead of failing the whole PDF. Big map pages can hit
    pypdf 7's safety limit on content-stream size (LimitReachedError, 'Reached maximum number of tokens per stream'); those
    pages are retried once with 5x the limit. Our PDFs come from the town's own site (listed in config.yaml), not from
    strangers, so the higher limit is acceptable."""
    from pypdf import PdfReader
    try:
        from pypdf import apply_configuration            # pypdf 7+ only
    except ImportError:
        apply_configuration = None
    reader = PdfReader(io.BytesIO(data))
    parts = []
    for i, page in enumerate(reader.pages):
        try:
            parts.append(page.extract_text() or "")
        except Exception as e:  # noqa: BLE001 - one bad page must not drop the document
            text = ""
            if apply_configuration and type(e).__name__ == "LimitReachedError":
                try:
                    with apply_configuration(stream_parsing_work_maximum_count=10_000_000):
                        text = PdfReader(io.BytesIO(data)).pages[i].extract_text() or ""
                except Exception:  # noqa: BLE001
                    pass
            parts.append(text)
    return "\n".join(p for p in parts if p)


def fetch_pdf(http: Http, cfg: dict, item: dict):
    r = http.get(item["url"])
    try:
        text = _pdf_text(r.content)
    except ImportError:
        text = f"PDF document '{item['title']}' ({len(r.content)} bytes). Install pypdf to index its text."
    return [{"url": item["url"], "title": item["title"], "text": text or item["title"], "source": "pdf",
             "tag": item.get("tag", "pdf"), "published": ""}], []


# --------------------------------------------------------------------------- ArcGIS (town GIS)
def fetch_arcgis_experience(http: Http, cfg: dict, item: dict):
    """Walk an ArcGIS Experience Builder app -> web maps -> layers; record each layer's feature count.
    Rising parcel/structure/address counts are a leading indicator of new construction & subdivision."""
    base = "https://www.arcgis.com/sharing/rest/content/items"
    app = http.get(f"{base}/{item['item_id']}/data", params={"f": "json"}).json()
    ids = set(re.findall(r'"(?:itemId|mapId|webmapId|id)"\s*:\s*"([0-9a-f]{32})"', json.dumps(app)))
    ids.discard(item["item_id"])
    layers, docs, metrics = [], [], []
    for wid in sorted(ids):
        try:
            meta = http.get(f"{base}/{wid}", params={"f": "json"}).json()
            if meta.get("type") != "Web Map":
                continue
            wm = http.get(f"{base}/{wid}/data", params={"f": "json"}).json()
            for lyr in wm.get("operationalLayers", []):
                for sub in [lyr] + lyr.get("layers", []):
                    if sub.get("url"):
                        layers.append((sub.get("title") or meta.get("title"), sub["url"]))
        except Exception:  # noqa: BLE001
            continue
    # The town's app also links Louisa County's map and a DEV copy of its own services. Keep only the wanted
    # services (config: service_include) and drop repeats, so counts and downloads are Farmville's.
    inc = [x.lower() for x in item.get("service_include", [])]
    seen_urls, kept = set(), []
    for title, url in layers:
        if (inc and not any(x in url.lower() for x in inc)) or url in seen_urls:
            continue
        seen_urls.add(url)
        kept.append((title, url))
    layers = kept
    period = datetime.now().strftime("%Y-%m-%d")
    lines = []
    for title, url in layers:
        try:
            info = http.get(url, params={"f": "json"}).json()
            fields = ", ".join(f["name"] for f in info.get("fields", [])[:40])
            cnt = http.get(url.rstrip("/") + "/query",
                           params={"where": "1=1", "returnCountOnly": "true", "f": "json"}).json().get("count")
            lines.append(f"Layer: {title}\nURL: {url}\nGeometry: {info.get('geometryType')}\nFeatures: {cnt}\nFields: {fields}")
            if cnt is not None:
                metrics.append({"source": "town_gis", "geo": "Town of Farmville",
                                "name": f"gis_feature_count:{title}", "period": period, "value": cnt, "unit": "count"})
        except Exception:  # noqa: BLE001
            lines.append(f"Layer: {title}\nURL: {url}\n(unavailable)")
    if lines:
        docs.append({"url": f"https://experience.arcgis.com/experience/{item['item_id']}",
                     "title": "Town of Farmville interactive GIS - layer inventory", "text": "\n\n".join(lines),
                     "source": "arcgis", "tag": item.get("tag", "town_gis"), "published": period})
    if item.get("download_features") and layers:
        from . import gis
        gdocs, gmetrics = gis.sync_layers(http, cfg, layers, item)
        docs += gdocs
        metrics += gmetrics
    return docs, metrics


# --------------------------------------------------------------------------- listings you collect by hand
LISTING_COLS = ("source", "listed_date", "address", "property_type", "acres", "sqft", "asking_price", "zoning", "url", "notes")


def fetch_listing_csv(cfg: dict):
    """Read imports/listings/*.csv (files starting with _ are ignored). CommercialCafe, LandSearch, Land.com and the
    big commercial sites block automated readers, so listings are typed or pasted in by hand (or by Claude from
    pages you share). Each row becomes a searchable listing and the counts and median price per acre are tracked."""
    from pathlib import Path
    folder = Path(cfg["_root"]) / cfg.get("sources", {}).get("listing_dir", "imports/listings")
    docs, per_acre, counts = [], {}, {}
    area = cfg["market"].get("listing_area", "Farmville area")
    for f in sorted(folder.glob("*.csv")):
        if f.name.startswith("_"):
            continue
        with open(f, newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                addr = (row.get("address") or "").strip()
                if not addr:
                    continue
                src = (row.get("source") or f.stem).strip()
                bits = [f"Listing at {addr}, {area}, from {src}."]
                for label, key in (("Type", "property_type"), ("Acres", "acres"), ("Square feet", "sqft"),
                                   ("Asking price", "asking_price"), ("Zoning", "zoning"), ("Listed", "listed_date"), ("Notes", "notes")):
                    if (row.get(key) or "").strip():
                        bits.append(f"{label}: {row[key].strip()}.")
                docs.append({"url": (row.get("url") or "").strip() or f"listing://{src}/{addr}",
                             "title": f"Listing: {addr} ({src})", "text": " ".join(bits), "source": "listing_csv",
                             "tag": "listing", "published": (row.get("listed_date") or "").strip()})
                counts[src] = counts.get(src, 0) + 1
                try:
                    price, acres = float(re.sub(r"[^\d.]", "", row["asking_price"])), float(re.sub(r"[^\d.]", "", row["acres"]))
                    if price and acres:
                        per_acre.setdefault(src, []).append(price / acres)
                except (KeyError, ValueError):
                    pass
    period = datetime.now().strftime("%Y-%m")
    metrics = [{"source": f"listings:{s_}", "geo": area, "name": "imported_listing_count", "period": period,
                "value": n, "unit": "count"} for s_, n in counts.items()]
    for s_, vals in per_acre.items():
        vals.sort()
        metrics.append({"source": f"listings:{s_}", "geo": area, "name": "median_asking_price_per_acre",
                        "period": period, "value": vals[len(vals) // 2], "unit": "usd"})
    return docs, metrics


# --------------------------------------------------------------------------- news
def fetch_rss(http: Http, cfg: dict, item: dict):
    root = ET.fromstring(http.get(item["url"]).content)
    docs = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        desc = BeautifulSoup(it.findtext("description") or "", "html.parser").get_text(" ", strip=True)
        body = it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
        if body:
            desc = BeautifulSoup(body, "html.parser").get_text("\n", strip=True)[:6000]
        pub = (it.findtext("pubDate") or "").strip()
        if link and title:
            docs.append({"url": link, "title": title, "text": f"{title}\n{pub}\n{desc}", "source": "rss",
                         "tag": item.get("tag", "news"), "published": pub})
    return docs[:40], []


def fetch_hasdata_news(cfg: dict):
    hd = cfg["sources"].get("hasdata", {})
    docs = []
    for q in hd.get("news_queries", []):
        res = hasdata("google-news", "--q", q, "--tbs", hd.get("news_window", "qdr:w"))
        for n in (res or {}).get("newsResults", []) if isinstance(res, dict) else []:
            docs.append({"url": n.get("link", ""), "title": n.get("title", ""), "source": "hasdata:google-news",
                         "text": f"{n.get('title', '')}\n{n.get('source', '')} {n.get('date', '')}\n{n.get('snippet', '')}",
                         "tag": "news", "published": n.get("date", "")})
    return [d for d in docs if d["url"]], []


def fetch_hasdata_listings(cfg: dict):
    """Active Redfin listings for each ZIP -> inventory snapshot metrics + one doc per listing."""
    docs, metrics = [], []
    period = datetime.now().strftime("%Y-%m-%d")
    for z in cfg["sources"].get("hasdata", {}).get("redfin_listing_zips", []):
        res = hasdata("redfin-listing", "--keyword", z, "--type", "forSale")
        props = (res or {}).get("properties", []) if isinstance(res, dict) else []
        prices = sorted(p.get("price") for p in props if isinstance(p.get("price"), (int, float)))
        if prices:
            metrics += [
                {"source": "hasdata_redfin", "geo": z, "name": "active_listings_snapshot", "period": period, "value": len(props), "unit": "count"},
                {"source": "hasdata_redfin", "geo": z, "name": "median_list_price_snapshot", "period": period,
                 "value": prices[len(prices) // 2], "unit": "usd"}]
        for p in props:
            addr = p.get("address") or p.get("streetAddress") or ""
            docs.append({"url": p.get("url") or f"redfin:{z}:{addr}", "title": f"Listing: {addr}", "source": "hasdata:redfin",
                         "tag": "listing", "published": period, "text": json.dumps(p)[:3000]})
    return docs, metrics


# --------------------------------------------------------------------------- free datasets
def _stream_lines(r, gz: bool):
    """Yield the lines of a streamed response as text, each ending in a newline. Reading `r.raw` through a text wrapper
    raised 'I/O operation on closed file' at the end of a long file and threw the whole download away, so this reads
    in chunks instead."""
    unzip = zlib.decompressobj(16 + zlib.MAX_WBITS) if gz else None      # 16 + MAX_WBITS = gzip framing
    rest = b""
    for chunk in r.iter_content(chunk_size=1 << 20):
        rest += unzip.decompress(chunk) if gz else chunk
        *lines, rest = rest.split(b"\n")
        for line in lines:
            yield line.decode("utf-8", "ignore").rstrip("\r") + "\n"
    if gz:
        rest += unzip.flush()
    if rest:
        yield rest.decode("utf-8", "ignore") + "\n"


def _stream_csv(http: Http, url: str, gz: bool = False, delimiter: str = ","):
    r = http.s.get(url, stream=True, timeout=600)
    try:
        r.raise_for_status()
        yield from csv.DictReader(_stream_lines(r, gz), delimiter=delimiter)
    finally:
        r.close()


RDC_FIELDS = {"median_listing_price": "usd", "active_listing_count": "count", "median_days_on_market": "days",
              "new_listing_count": "count", "price_reduced_count": "count", "pending_listing_count": "count",
              "median_listing_price_per_square_foot": "usd", "total_listing_count": "count", "pending_ratio": "ratio"}


def _realtor_geos(cfg: dict, level: str):
    """(url, csv key, {id: label}) for one Realtor.com level. Farmville uses one zip/county; a multi-county market lists
    market.counties = [{fips, name}] and a metro uses market.metro_cbsa / metro_name."""
    m = cfg["market"]
    base = "https://econdata.s3-us-west-2.amazonaws.com/Reports/Core/RDC_Inventory_Core_Metrics_"
    if level == "zip":
        return base + "Zip_History.csv", "postal_code", {m["zip"]: m["zip"]}
    if level == "metro":
        return base + "Metro_History.csv", "cbsa_code", {m["metro_cbsa"]: m.get("metro_name", m["metro_cbsa"])}
    geos = {c["fips"]: c["name"] for c in m["counties"]} if m.get("counties") else {m["county_fips"]: m["county_name"]}
    return base + "County_History.csv", "county_fips", geos


def fetch_realtor(http: Http, cfg: dict, level: str):
    url, key, geos = _realtor_geos(cfg, level)
    metrics = []
    for row in _stream_csv(http, url):
        geo = geos.get((row.get(key) or "").strip().zfill(5 if key == "county_fips" else 0))
        if not geo:
            continue
        ym = (row.get("month_date_yyyymm") or "").strip()
        if len(ym) != 6:
            continue
        period = f"{ym[:4]}-{ym[4:]}"
        for f, unit in RDC_FIELDS.items():
            if row.get(f) not in (None, ""):
                metrics.append({"source": "realtor_research", "geo": geo, "name": f, "period": period, "value": row[f], "unit": unit})
    return [], metrics


def fetch_zillow_zhvi(http: Http, cfg: dict, level: str = "zip"):
    """Zillow Home Value Index. level zip (default, Farmville), metro (market.zillow_metro, e.g. "Richmond, VA") or
    county (market.counties, matched on FIPS)."""
    m = cfg["market"]
    tail = "_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"
    name = {"zip": "Zip", "metro": "Metro", "county": "County"}[level]
    if level == "zip":
        match = lambda r: {m["zip"]: m["zip"]}.get(r.get("RegionName"))
    elif level == "metro":
        match = lambda r: {m["zillow_metro"]: m["zillow_metro"]}.get(r.get("RegionName"))
    else:
        fips = {c["fips"]: c["name"] for c in m.get("counties", [])}
        match = lambda r: fips.get((r.get("StateCodeFIPS", "") + r.get("MunicipalCodeFIPS", "")).strip())
    metrics = []
    for row in _stream_csv(http, "https://files.zillowstatic.com/research/public_csvs/zhvi/" + name + tail):
        geo = match(row)
        if not geo:
            continue
        dates = sorted(k for k in row if re.match(r"\d{4}-\d{2}-\d{2}", k))[-36:]
        metrics += [{"source": "zillow_zhvi", "geo": geo, "name": "home_value_index", "period": d[:7], "value": row[d], "unit": "usd"}
                    for d in dates if row[d]]
        if level != "county":
            break
    return [], metrics


def fetch_fred(http: Http, cfg: dict, series: str = "MORTGAGE30US"):
    # FRED stalls (read timeout) on automated requests that give no contact address, so identify ourselves with one. This is
    # honest identification, not a disguise. Wait longer than usual and try up to 3 times, since FRED can be slow.
    ua = f"{cfg['http']['user_agent']} (+{cfg['http'].get('contact_url', 'https://github.com/jbbradley7775/Farmville-Agent-')})"
    rows = list(csv.DictReader(io.StringIO(http.get(
        "https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": series}, headers={"User-Agent": ua},
        timeout=60, retries=2).text)))
    out = []
    for r in rows[-104:]:
        date = r.get("observation_date") or r.get("DATE")
        if r.get(series) not in (None, "", "."):
            out.append({"source": "fred", "geo": cfg["market"].get("metro_name", "US") if "HPI" in series else "US", "name": series.lower(), "period": date, "value": r[series],
                        "unit": "pct" if "MORTGAGE" in series else "index"})
    return [], out


ACS_VARS = {"B25077_001E": ("acs_median_home_value", "usd"), "B19013_001E": ("acs_median_household_income", "usd"),
            "B25064_001E": ("acs_median_gross_rent", "usd"), "B25003_002E": ("acs_owner_occupied_units", "count"),
            "B25003_003E": ("acs_renter_occupied_units", "count"), "B25002_003E": ("acs_vacant_units", "count"),
            "B01003_001E": ("acs_population", "count")}


def fetch_census(http: Http, cfg: dict):
    yr = cfg["sources"]["datasets"].get("census_acs_year", 2024)
    params = {"get": "NAME," + ",".join(ACS_VARS), "for": f"zip code tabulation area:{cfg['market']['zip']}"}
    if os.environ.get("CENSUS_API_KEY"):
        params["key"] = os.environ["CENSUS_API_KEY"]
    data = http.get(f"https://api.census.gov/data/{yr}/acs/acs5", params=params).json()
    hdr, row = data[0], data[1]
    rec = dict(zip(hdr, row))
    return [], [{"source": "census_acs5", "geo": cfg["market"]["zip"], "name": n, "period": str(yr), "value": rec[v], "unit": u}
                for v, (n, u) in ACS_VARS.items() if rec.get(v) not in (None, "", "-666666666")]


REDFIN_FIELDS = {"MEDIAN_SALE_PRICE": "usd", "HOMES_SOLD": "count", "INVENTORY": "count", "MEDIAN_DOM": "days",
                 "AVG_SALE_TO_LIST": "ratio", "SOLD_ABOVE_LIST": "ratio", "MONTHS_OF_SUPPLY": "months",
                 "PRICE_DROPS": "ratio", "MEDIAN_PPSF": "usd", "NEW_LISTINGS": "count", "PENDING_SALES": "count"}


def fetch_redfin_tracker(http: Http, cfg: dict):
    url = "https://redfin-public-data.s3.us-west-2.amazonaws.com/redfin_market_tracker/city_market_tracker.tsv000.gz"
    out, cutoff = [], (datetime.now() - timedelta(days=3 * 365)).strftime("%Y-%m-%d")
    city = cfg["market"]["name"].split(",")[0].strip().lower()
    for row in _stream_csv(http, url, gz=True, delimiter="\t"):
        row = {k.strip('"').upper(): (v or "").strip('"') for k, v in row.items() if k}
        if row.get("CITY", "").lower() != city or row.get("STATE_CODE") != "VA":
            continue
        if row.get("PROPERTY_TYPE") != "All Residential" or row.get("PERIOD_BEGIN", "") < cutoff:
            continue
        for f, unit in REDFIN_FIELDS.items():
            if row.get(f) not in (None, "", "NA"):
                out.append({"source": "redfin_tracker", "geo": cfg["market"]["name"], "name": f.lower(),
                            "period": row["PERIOD_BEGIN"][:7], "value": row[f], "unit": unit})
    return [], out
