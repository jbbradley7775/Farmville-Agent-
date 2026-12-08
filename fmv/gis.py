"""Town of Farmville GIS: download the vector layers, describe features in words for the vector DB,
and answer exact spatial questions with shapely.

Two halves that share one download:
  sync_layers()  -> saves each layer as GeoJSON in <data>/gis/ and returns documents for the vector DB:
                    one description per parcel plus summaries per zone, ward-free district, address use, etc.
  GisData        -> loads those files and answers measured questions (acres, distance, inside a district,
                    nearest water/sewer main, vacant or built) that embeddings cannot.
Descriptions carry the parcel number, so a fuzzy search hit can be looked up exactly with GisData.

Geometry is projected to a local flat grid in metres (equirectangular around the data's centre), which is
accurate to well under 0.1% across a town-sized area, so no pyproj is needed.
"""
import json
import math
import re
import statistics
from datetime import datetime
from pathlib import Path

try:
    import numpy as np
    from shapely import transform as _shp_transform
    from shapely.geometry import Point, shape
    from shapely.strtree import STRtree
except ImportError:  # shapely is optional; GIS download/query is skipped without it
    shape = None

M_PER_DEG_LAT = 110540.0
M_PER_DEG_LON = 111320.0
FT_PER_M = 3.28084
MI_PER_M = 1 / 1609.344
ACRE_M2 = 4046.8564224

PARCEL_TAG, SUMMARY_TAG = "gis_parcel", "gis_summary"
DISTRICTS = {"historic district": "Historic District",
             "enterprise tourism zone": "Enterprise Tourism Zone",
             "main street district": "Main Street District"}


_UPPER = {"LLC", "PLLC", "INC", "LP", "LLP", "DC", "PC", "PA", "VA", "NC", "SC", "MD", "DC", "WV", "TN", "PO", "II", "III", "IV", "USA", "US", "TR", "ETAL", "ETALS"}


def _nice(text: str) -> str:
    """'FARMVILLE FARMS LLC' -> 'Farmville Farms LLC'; '1ST ST' -> '1st St'. Source data is all upper case."""
    out = []
    for w in (text or "").strip().split():
        bare = w.strip(".,;")
        out.append(w.upper() if bare.upper() in _UPPER else re.sub(r"^(\d+)(ST|ND|RD|TH)$", lambda m: m[1] + m[2].lower(), w.title()))
    return " ".join(out)


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")


def gis_dir(cfg: dict) -> Path:
    d = Path(cfg["storage"]["dir"]) / "gis"
    d.mkdir(parents=True, exist_ok=True)
    return d


# --------------------------------------------------------------------------- download
def download_layer(http, url: str) -> dict:
    """Page through an ArcGIS FeatureServer layer and return a GeoJSON FeatureCollection in lon/lat."""
    info = http.get(url, params={"f": "json"}).json()
    page = min(int(info.get("maxRecordCount") or 1000), 2000)
    oid = info.get("objectIdField") or "OBJECTID"
    feats, offset = [], 0
    while True:
        r = http.get(url.rstrip("/") + "/query", params={
            "where": "1=1", "outFields": "*", "outSR": 4326, "f": "geojson", "geometryPrecision": 6,
            "orderByFields": oid, "resultOffset": offset, "resultRecordCount": page}).json()
        batch = r.get("features") or []
        feats += batch
        offset += len(batch)
        if len(batch) < page:
            break
    return {"type": "FeatureCollection", "features": feats}


def _coord_bounds(feats):
    xs, ys = [], []

    def walk(c):
        if c and isinstance(c[0], (int, float)):
            xs.append(c[0]); ys.append(c[1])
        else:
            for sub in c:
                walk(sub)
    for ft in feats:
        g = ft.get("geometry")
        if g and g.get("coordinates"):
            walk(g["coordinates"])
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def _inside(b, ref, pad=0.05):
    return b is not None and b[0] >= ref[0] - pad and b[1] >= ref[1] - pad and b[2] <= ref[2] + pad and b[3] <= ref[3] + pad


def _repair_misplaced(fc: dict, ref) -> str | None:
    """The Town's Historic District and Main Street District layers are declared Web Mercator but hold Virginia South
    State Plane feet (EPSG:2284), which lands them in western China. If a layer falls outside the town, reinterpret its
    numbers as 2284 and keep the result only if it then lands inside the town. Returns a note, or None if not fixable."""
    try:
        from pyproj import Transformer
    except ImportError:
        return None
    tr = Transformer.from_crs(2284, 4326, always_xy=True)
    R = 6378137.0

    def fix(c):
        if c and isinstance(c[0], (int, float)):
            x = math.radians(c[0]) * R                                   # lon/lat back to the mercator numbers that were stored
            y = math.log(math.tan(math.pi / 4 + math.radians(c[1]) / 2)) * R
            lon, lat = tr.transform(x, y)
            return [round(lon, 6), round(lat, 6)]
        return [fix(sub) for sub in c]
    fixed = [dict(ft, geometry=dict(ft["geometry"], coordinates=fix(ft["geometry"]["coordinates"])))
             if ft.get("geometry") else ft for ft in fc["features"]]
    if _inside(_coord_bounds(fixed), ref):
        fc["features"] = fixed
        return "re-projected from Virginia South State Plane (EPSG:2284, feet): the Town's layer is georeferenced wrongly"
    return None


def sync_layers(http, cfg: dict, layers: list[tuple[str, str]], item: dict):
    """Download the wanted layers, save them as GeoJSON, and build vector-DB documents from them.
    Returns (docs, metrics)."""
    if shape is None:
        raise RuntimeError("shapely is not installed (pip install shapely) - skipping GIS download")
    gcfg = cfg.get("gis", {})
    wanted = {t.lower() for t in gcfg.get("download_layers", [])}
    out = gis_dir(cfg)
    today = datetime.now().strftime("%Y-%m-%d")
    fetched = {}
    for title, url in layers:
        if not wanted or title.lower() in wanted:
            fc = download_layer(http, url)
            fc["fmv"] = {"title": title, "url": url, "downloaded": today}
            fetched[title] = fc
    ref = _coord_bounds(next((fc["features"] for t, fc in fetched.items() if t.lower() == "parcels"), []))
    skipped = []
    for title, fc in fetched.items():
        if ref and title.lower() != "parcels" and not _inside(_coord_bounds(fc["features"]), ref, pad=0.05):
            note = _repair_misplaced(fc, ref)
            if note is None:
                skipped.append(title)                      # unfixable: never save a layer that sits in the wrong place
                continue
            fc["fmv"]["repaired"] = note
        (out / f"{_slug(title)}.geojson").write_text(json.dumps(fc, separators=(",", ":")))
    for title in skipped:
        stale = out / f"{_slug(title)}.geojson"
        if stale.exists():
            stale.unlink()
    data = GisData.load(cfg)
    if data is None:
        return [], []
    docs = data.documents(gcfg, item.get("tag", "town_gis"), today)
    return docs, []


# --------------------------------------------------------------------------- loaded data
class GisData:
    def __init__(self, layers: dict, meta: dict, cfg: dict):
        self.cfg = cfg
        self.meta = meta
        self.lon0, self.lat0 = self._center(layers)
        self.kx = M_PER_DEG_LON * math.cos(math.radians(self.lat0))
        self.ky = M_PER_DEG_LAT
        self.parcels, self.buildings, self.addresses = [], [], []
        self.districts, self.water, self.sewer = {}, [], []
        self._build(layers)

    # ---- loading
    @classmethod
    def load(cls, cfg: dict):
        if shape is None:
            return None
        layers, meta = {}, {}
        for f in sorted(gis_dir(cfg).glob("*.geojson")):
            fc = json.loads(f.read_text())
            title = (fc.get("fmv") or {}).get("title") or f.stem
            layers[title.lower()] = fc.get("features", [])
            meta[title.lower()] = fc.get("fmv", {})
        return cls(layers, meta, cfg) if layers.get("parcels") else None

    @staticmethod
    def _center(layers):
        xs, ys = [], []
        for ft in layers.get("parcels", [])[:3000]:
            g = ft.get("geometry")
            if g and g.get("coordinates"):
                c = g["coordinates"]
                while isinstance(c[0], list):
                    c = c[0]
                xs.append(c[0]); ys.append(c[1])
        return (statistics.fmean(xs), statistics.fmean(ys)) if xs else (-78.39, 37.30)

    def _project(self, geom):
        def f(coords):
            out = np.array(coords, dtype=float)
            out[:, 0] = (out[:, 0] - self.lon0) * self.kx
            out[:, 1] = (out[:, 1] - self.lat0) * self.ky
            return out
        return _shp_transform(geom, f)

    def unproject(self, x, y):
        return (self.lat0 + y / self.ky, self.lon0 + x / self.kx)

    def _geoms(self, feats):
        out = []
        for ft in feats:
            g = ft.get("geometry")
            if not g:
                continue
            try:
                out.append((ft.get("properties") or {}, self._project(shape(g))))
            except Exception:  # noqa: BLE001 - one bad geometry should not drop the layer
                continue
        return out

    def _build(self, layers):
        for name, label in DISTRICTS.items():
            for _p, g in self._geoms(layers.get(name, [])):
                self.districts[label] = g
        self.water = [g for _p, g in self._geoms(layers.get("water lines", []))]
        self.sewer = [g for _p, g in self._geoms(layers.get("sewer lines", []))]
        self.buildings = [g for _p, g in self._geoms(layers.get("building footprints", []))]
        self.addresses = self._geoms(layers.get("addresspoints", []))
        self._tree = {"water": STRtree(self.water) if self.water else None,
                      "sewer": STRtree(self.sewer) if self.sewer else None}
        bpts = [b.representative_point() for b in self.buildings]
        btree = STRtree(bpts) if bpts else None
        main = self.districts.get("Main Street District")
        self.downtown = main.centroid if main is not None else None
        gcfg = self.cfg.get("gis", {})
        self.landmarks = {}
        for lm in gcfg.get("landmarks", []) or []:
            self.landmarks[lm["name"].lower()] = (lm["name"], Point((lm["lon"] - self.lon0) * self.kx,
                                                                    (lm["lat"] - self.lat0) * self.ky))
        self.landmarks["downtown"] = ("downtown Farmville (center of the Main Street District)", self.downtown) \
            if self.downtown is not None else None
        self.landmarks = {k: v for k, v in self.landmarks.items() if v}

        seen = {}
        for p, g in self._geoms(layers.get("parcels", [])):
            num = (p.get("ParcelNum") or "").strip()
            key = num or f"oid{p.get('OBJECTID')}"
            if key in seen:                         # duplicate parcel numbers exist (split or multi-part parcels)
                key = f"{key}-oid{p.get('OBJECTID')}"
            seen[key] = True
            rp = g.representative_point()
            acres = p.get("Acres")
            acres = float(acres) if isinstance(acres, (int, float)) and acres else g.area / ACRE_M2
            rec = {
                "id": key, "parcel_num": num, "address": _nice(p.get("ParcelAddress")),
                "owner": _nice(p.get("Owner")), "owner_mail": _nice(p.get("OwnerAddress2")),
                "zoning": (p.get("Zoning") or "").strip(), "use": (p.get("Use_") or "").strip().title(),
                "ward": (p.get("Ward") or "").strip(), "acres": round(acres, 3), "deed": (p.get("Deed") or "").strip(),
                "geom": g, "pt": rp,
                "districts": [n for n, dg in self.districts.items() if dg.contains(rp)],
                "buildings": int(len(btree.query(g, predicate="contains"))) if btree is not None else None,
                "water_ft": self._nearest_ft("water", g), "sewer_ft": self._nearest_ft("sewer", g),
            }
            rec["dist_downtown_mi"] = round(rp.distance(self.downtown) * MI_PER_M, 2) if self.downtown is not None else None
            self.parcels.append(rec)
        by_acres = sorted((r["acres"] for r in self.parcels), reverse=True)
        for r in self.parcels:
            r["acre_rank"] = sum(1 for a in by_acres if a > r["acres"]) + 1
        self.n = len(self.parcels)

    def _nearest_ft(self, kind, geom):
        tree = self._tree.get(kind)
        if tree is None:
            return None
        i = tree.nearest(geom)
        return round(geom.distance(getattr(self, kind)[int(i)]) * FT_PER_M)

    # ---- descriptions for the vector DB
    @staticmethod
    def _ft_phrase(ft):
        return "touches the parcel" if ft == 0 else f"about {round(ft, -1):.0f} ft away"

    @staticmethod
    def _size_word(a):
        return ("very small lot" if a < 0.15 else "small lot" if a < 0.5 else "mid-size lot" if a < 2
                else "large parcel" if a < 10 else "very large tract")

    @staticmethod
    def _distance_band(mi):
        return ("in the downtown core" if mi < 0.5 else "near downtown" if mi < 1.5 else "away from downtown" if mi < 3 else "on the outskirts")

    def describe(self, r, include_owner=True) -> str:
        """One paragraph per parcel. Written for an embedding model: the qualities people search by (size, use, zone,
        vacant or built, near downtown, utilities) come first in plain words; the parcel number comes last."""
        built = r["buildings"]
        state = "undeveloped, no mapped building" if built == 0 else ("developed" if built else "")
        use = (r["use"] or "unclassified").lower()
        head = f"{self._size_word(r['acres']).capitalize()}, {state + ', ' if state else ''}{use} land, zoned {r['zoning'] or 'unknown'}"
        if r["dist_downtown_mi"] is not None:
            head += f", {self._distance_band(r['dist_downtown_mi'])} ({r['dist_downtown_mi']:.1f} miles)"
        bits = [head + f". {r['acres']:.2f} acres, #{r['acre_rank']:,} of {self.n:,} town parcels by size."]
        bits.append(f"Located at {r['address']}, Farmville, VA" + (f", ward {r['ward']}." if r["ward"] else ".") if r["address"]
                    else f"Farmville, VA, no street address" + (f", ward {r['ward']}." if r["ward"] else "."))
        if built:
            bits.append(f"{built} mapped building{'s' if built > 1 else ''}.")
        if r["districts"]:
            bits.append("Inside the " + " and the ".join(r["districts"]) + ".")
        util = [f"{label} {self._ft_phrase(r[key])}" for label, key in (("Town water main", "water_ft"), ("sewer main", "sewer_ft"))
                if r[key] is not None]
        if util:
            near = all(r[k] is not None and r[k] <= 100 for k in ("water_ft", "sewer_ft"))
            bits.append(("Water and sewer service at the lot. " if near else "") + "Nearest mapped " + ", ".join(util) + ".")
        if include_owner and r["owner"]:
            away = bool(r["owner_mail"]) and "farmville" not in r["owner_mail"].lower()
            bits.append(f"Owner of record: {r['owner']}" + (f", out-of-town owner (mailing address {r['owner_mail']})." if away else "."))
        bits.append(f"Parcel number {r['parcel_num'] or r['id']}.")
        return " ".join(bits)

    def documents(self, gcfg: dict, tag: str, today: str) -> list[dict]:
        docs = []
        incl_owner = gcfg.get("include_owner_names", True)
        if gcfg.get("embed_parcels", True):
            for r in self.parcels:
                docs.append({"url": f"gis://parcel/{r['id']}", "title": f"Parcel {r['parcel_num'] or r['id']} - {r['address'] or 'no address'}",
                             "text": self.describe(r, incl_owner), "source": "arcgis", "tag": PARCEL_TAG,
                             "published": today, "bulk": True})
        docs += self._summaries(tag, today)
        return docs

    def _summaries(self, tag, today):
        out = []

        def add(slug, title, text):
            out.append({"url": f"gis://summary/{slug}", "title": title, "text": text, "source": "arcgis",
                        "tag": SUMMARY_TAG, "published": today, "bulk": True})

        def block(rows):
            n = len(rows)
            acres = sum(r["acres"] for r in rows)
            big = sorted(rows, key=lambda r: -r["acres"])[:5]
            uses = {}
            for r in rows:
                uses[r["use"] or "unknown"] = uses.get(r["use"] or "unknown", 0) + 1
            vac = sum(1 for r in rows if r["buildings"] == 0)
            return (f"{n} parcels, {acres:,.0f} total acres (median {statistics.median(r['acres'] for r in rows):.2f}). "
                    f"{vac} have no mapped building. Land use mix: " + ", ".join(f"{u} {c}" for u, c in sorted(uses.items(), key=lambda x: -x[1])[:6])
                    + ". Largest: " + "; ".join(f"{r['address'] or r['parcel_num']} ({r['acres']:.1f} ac, {r['use'] or 'n/a'})" for r in big) + ".")

        for z in sorted({r["zoning"] for r in self.parcels if r["zoning"]}):
            add(f"zone/{z}", f"Town GIS: zoning district {z}", f"Zoning district {z} in the Town of Farmville. " + block([r for r in self.parcels if r["zoning"] == z]))
        for d in self.districts:
            rows = [r for r in self.parcels if d in r["districts"]]
            if rows:
                add(f"district/{_slug(d)}", f"Town GIS: {d}", f"Parcels inside the {d}. " + block(rows))
        vac = [r for r in self.parcels if r["buildings"] == 0 and r["acres"] >= 1]
        if vac:
            add("vacant-1ac", "Town GIS: vacant parcels of 1 acre or more",
                "Parcels of 1 acre or more with no mapped building footprint (likely vacant). " + block(vac))
        if self.addresses:
            uses, streets = {}, {}
            for p, _g in self.addresses:
                use = (p.get("ADDRESS_USE") or "").strip().title() or "Unknown"
                uses[use] = uses.get(use, 0) + 1
                s = (p.get("STREET_NAME_FULL") or "").strip().title()
                if s:
                    streets[s] = streets.get(s, 0) + 1
            add("address-points", "Town GIS: address points",
                f"{len(self.addresses)} address points in the Town of Farmville (a rise over time suggests new construction). By use: "
                + ", ".join(f"{u} {c}" for u, c in sorted(uses.items(), key=lambda x: -x[1])[:8]) + ". Busiest streets: "
                + ", ".join(f"{s} {c}" for s, c in sorted(streets.items(), key=lambda x: -x[1])[:10]) + ".")
        add("layers", "Town GIS: downloaded layers",
            "Layers downloaded from the Town of Farmville ArcGIS service: " + "; ".join(
                f"{m.get('title')} ({m.get('downloaded')})" + (f" [{m['repaired']}]" if m.get("repaired") else "")
                for m in self.meta.values()) + ". Data is compiled by the Town and is not a legal survey.")
        return out

    # ---- exact queries
    def _resolve_near(self, near: str):
        if not near:
            return None
        q = near.strip().lower()
        if q in self.landmarks:
            return self.landmarks[q]
        for r in self.parcels:
            if r["parcel_num"].lower() == q:
                return (f"parcel {r['parcel_num']}", r["pt"])
        for p, g in self.addresses:
            if q == (p.get("ADDRESS_FULL") or "").strip().lower():
                return (near, g.centroid)
        for r in self.parcels:
            if q in r["address"].lower():
                return (f"{r['address']} (parcel {r['parcel_num']})", r["pt"])
        return None

    def query(self, zoning=None, use=None, min_acres=None, max_acres=None, owner_contains=None, address_contains=None,
              parcel_num=None, in_district=None, vacant=None, out_of_town_owner=None, near=None, within_miles=None,
              max_water_ft=None, max_sewer_ft=None, sort_by="acres", limit=15):
        ref = None
        if near:
            ref = self._resolve_near(near)
            if ref is None:
                return {"error": f"Could not place '{near}'. Use a parcel number, a street address from the town, 'downtown', "
                                 f"or one of: {', '.join(v[0] for v in self.landmarks.values())}."}
        rows = []
        for r in self.parcels:
            if zoning and r["zoning"].lower() not in {z.strip().lower() for z in str(zoning).split(",")}:
                continue
            if use and use.lower() not in r["use"].lower():
                continue
            if min_acres is not None and r["acres"] < float(min_acres):
                continue
            if max_acres is not None and r["acres"] > float(max_acres):
                continue
            if owner_contains and owner_contains.lower() not in r["owner"].lower():
                continue
            if address_contains and address_contains.lower() not in r["address"].lower():
                continue
            if parcel_num and parcel_num.lower() not in r["parcel_num"].lower():
                continue
            if in_district and not any(in_district.lower() in d.lower() for d in r["districts"]):
                continue
            if vacant is not None and (r["buildings"] == 0) != bool(vacant):
                continue
            if out_of_town_owner is not None and (bool(r["owner_mail"]) and "farmville" not in r["owner_mail"].lower()) != bool(out_of_town_owner):
                continue
            if max_water_ft is not None and (r["water_ft"] is None or r["water_ft"] > float(max_water_ft)):
                continue
            if max_sewer_ft is not None and (r["sewer_ft"] is None or r["sewer_ft"] > float(max_sewer_ft)):
                continue
            d = None
            if ref is not None:
                d = r["pt"].distance(ref[1]) * MI_PER_M
                if within_miles is not None and d > float(within_miles):
                    continue
            rows.append((r, d))
        key = (lambda t: t[1] if t[1] is not None else 1e9) if sort_by == "distance" else (lambda t: -t[0]["acres"])
        rows.sort(key=key)
        dl = self.meta.get("parcels", {}).get("downloaded")
        return {"source": "Town of Farmville GIS (ArcGIS Farmville_WL_P), downloaded " + str(dl) + "; not a legal survey",
                "matches": len(rows), "showing": min(len(rows), int(limit)),
                "measured_from": ref[0] if ref else None,
                "parcels": [{"parcel_num": r["parcel_num"], "address": r["address"], "zoning": r["zoning"], "land_use": r["use"],
                             "acres": r["acres"], "owner": r["owner"], "districts": r["districts"], "buildings": r["buildings"],
                             "miles_from_downtown": r["dist_downtown_mi"], "water_main_ft": r["water_ft"], "sewer_main_ft": r["sewer_ft"],
                             **({"miles_from_reference": round(d, 2)} if d is not None else {}),
                             "lat_lon": [round(v, 5) for v in self.unproject(r["pt"].x, r["pt"].y)]}
                            for r, d in rows[:int(limit)]]}
