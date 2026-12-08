"""Storage: a vector store for documents (RAG) and a SQLite DB for metric time series + change events."""
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .embed import Embedder


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")  # UTC, sqlite-comparable


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "ignore")).hexdigest()


def chunk_text(text: str, size: int = 1200, overlap: int = 150) -> list[str]:
    paras = [p.strip() for p in text.split("\n") if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        while len(p) > size:                      # hard-split very long paragraphs
            head, p = p[:size], p[size - overlap:]
            if cur:
                chunks.append(cur); cur = ""
            chunks.append(head)
        if len(cur) + len(p) + 1 > size and cur:
            chunks.append(cur)
            cur = cur[-overlap:] + "\n" + p
        else:
            cur = (cur + "\n" + p) if cur else p
    if cur:
        chunks.append(cur)
    return chunks


# --------------------------------------------------------------------------- vector stores
class LocalVectorStore:
    """Tiny numpy-backed store persisted to disk. Fine for tens of thousands of chunks."""

    def __init__(self, path: Path):
        self.path = path
        self.ids, self.texts, self.metas, self.vecs = [], [], [], None
        if (path / "local_index.json").exists():
            d = json.loads((path / "local_index.json").read_text())
            self.ids, self.texts, self.metas = d["ids"], d["texts"], d["metas"]
            self.vecs = np.load(path / "local_vecs.npy")

    def _save(self):
        self.path.mkdir(parents=True, exist_ok=True)
        (self.path / "local_index.json").write_text(json.dumps({"ids": self.ids, "texts": self.texts, "metas": self.metas}))
        np.save(self.path / "local_vecs.npy", self.vecs if self.vecs is not None else np.zeros((0, 1)))

    def upsert(self, ids, texts, metas, embs):
        idx = {i: n for n, i in enumerate(self.ids)}
        new = np.asarray(embs, dtype=np.float32)
        if self.vecs is None or len(self.vecs) == 0:
            self.vecs = np.zeros((0, new.shape[1]), dtype=np.float32)
        for k, (i, t, m) in enumerate(zip(ids, texts, metas)):
            if i in idx:
                n = idx[i]; self.texts[n] = t; self.metas[n] = m; self.vecs[n] = new[k]
            else:
                self.ids.append(i); self.texts.append(t); self.metas.append(m)
                self.vecs = np.vstack([self.vecs, new[k:k + 1]])
                idx[i] = len(self.ids) - 1
        self._save()

    def delete_where(self, key, value):
        keep = [n for n, m in enumerate(self.metas) if m.get(key) != value]
        self.ids = [self.ids[n] for n in keep]; self.texts = [self.texts[n] for n in keep]
        self.metas = [self.metas[n] for n in keep]
        self.vecs = self.vecs[keep] if self.vecs is not None and len(keep) else None
        self._save()

    def query(self, emb, k=6, where=None):
        if self.vecs is None or not len(self.ids):
            return []
        q = np.asarray(emb, dtype=np.float32)
        sims = self.vecs @ q / (np.linalg.norm(self.vecs, axis=1) * (np.linalg.norm(q) or 1) + 1e-9)
        order = np.argsort(-sims)
        out = []
        for n in order:
            m = self.metas[n]
            if where and any(m.get(a) != b for a, b in where.items()):
                continue
            out.append({"text": self.texts[n], "meta": m, "score": float(sims[n])})
            if len(out) >= k:
                break
        return out

    def count(self):
        return len(self.ids)


class ChromaVectorStore:
    def __init__(self, path: Path):
        import chromadb
        self.client = chromadb.PersistentClient(path=str(path / "chroma"))
        self.col = self.client.get_or_create_collection("farmville", metadata={"hnsw:space": "cosine"})

    def upsert(self, ids, texts, metas, embs):
        self.col.upsert(ids=ids, documents=texts, metadatas=metas, embeddings=embs)

    def delete_where(self, key, value):
        self.col.delete(where={key: value})

    def query(self, emb, k=6, where=None):
        if self.col.count() == 0:
            return []
        r = self.col.query(query_embeddings=[emb], n_results=k, where=where or None)
        return [{"text": t, "meta": m, "score": 1 - d}
                for t, m, d in zip(r["documents"][0], r["metadatas"][0], r["distances"][0])]

    def count(self):
        return self.col.count()


class KnowledgeBase:
    """Document side: chunk -> embed -> upsert, skipping unchanged content."""

    def __init__(self, cfg: dict, db: "MetricsDB"):
        self.cfg, self.db = cfg, db
        self.embedder = Embedder(cfg)
        path = Path(cfg["storage"]["dir"])
        backend = cfg["storage"].get("vector_backend", "local")
        if backend == "chroma":
            try:
                self.vs = ChromaVectorStore(path)
            except ImportError:
                print("[warn] chromadb not installed - using local numpy vector store")
                self.vs = LocalVectorStore(path)
        else:
            self.vs = LocalVectorStore(path)

    def add_document(self, doc: dict) -> str:
        """Returns 'new', 'changed' or 'unchanged'."""
        text = (doc.get("text") or "").strip()
        if not text:
            return "unchanged"
        url = doc["url"]
        h = sha(text)
        prev = self.db.page_hash(url)
        if prev == h:
            return "unchanged"
        if prev is not None:
            self.vs.delete_where("url", url)
        chunks = chunk_text(text)
        meta_base = {k: str(doc.get(k, "")) for k in ("url", "title", "source", "tag", "published")}
        meta_base["fetched_at"] = now_iso()
        ids = [f"{sha(url)[:16]}-{i}" for i in range(len(chunks))]
        header = f"[{doc.get('title', '')}] ({url})\n"
        embs = self.embedder.embed([header + c for c in chunks])
        self.vs.upsert(ids, [header + c for c in chunks], [dict(meta_base, chunk=i) for i in range(len(chunks))], embs)
        self.db.set_page(url, h, doc.get("title", ""), doc.get("tag", ""))
        return "new" if prev is None else "changed"

    def add_documents(self, docs: list[dict], batch: int = 128) -> dict:
        """Bulk add_document for many small single-chunk documents (e.g. one per GIS parcel): one embedding call
        and one DB commit per batch, and unchanged documents are skipped. Returns {url: 'new'|'changed'|'unchanged'}."""
        status, todo = {}, []
        for doc in docs:
            text = (doc.get("text") or "").strip()[:1200]       # descriptions are written to fit one chunk
            if not text:
                continue
            h, prev = sha(text), self.db.page_hash(doc["url"])
            status[doc["url"]] = "unchanged" if prev == h else ("new" if prev is None else "changed")
            if prev != h:
                todo.append((doc, text, h))
        for i in range(0, len(todo), batch):
            part = todo[i:i + batch]
            # Embed the description alone: a title/URL header full of parcel numbers pulls vectors toward the IDs.
            # The stored text keeps the header so search hits show what they are.
            shown = [f"[{d.get('title', '')}] ({d['url']})\n{t}" for d, t, _h in part]
            metas = [dict({k: str(d.get(k, "")) for k in ("url", "title", "source", "tag", "published")},
                          fetched_at=now_iso(), chunk=0) for d, _t, _h in part]
            self.vs.upsert([f"{sha(d['url'])[:16]}-0" for d, _t, _h in part], shown, metas,
                           self.embedder.embed([t for _d, t, _h in part]))
            self.db.set_pages([(d["url"], h, d.get("title", ""), d.get("tag", "")) for d, _t, h in part])
        return status

    def search(self, query: str, k: int = 6, tag: str | None = None):
        emb = self.embedder.embed([query])[0]
        return self.vs.query(emb, k=k, where={"tag": tag} if tag else None)


# --------------------------------------------------------------------------- metrics + events
class MetricsDB:
    def __init__(self, cfg: dict):
        self.conn = sqlite3.connect(Path(cfg["storage"]["dir"]) / "market.db")
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS metrics(
            source TEXT, geo TEXT, name TEXT, period TEXT, value REAL, unit TEXT, fetched_at TEXT,
            PRIMARY KEY(source, geo, name, period));
        CREATE TABLE IF NOT EXISTS pages(url TEXT PRIMARY KEY, hash TEXT, title TEXT, tag TEXT, updated_at TEXT);
        CREATE TABLE IF NOT EXISTS events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, kind TEXT, source TEXT, title TEXT, detail TEXT, url TEXT);
        CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, summary TEXT);
        """)

    # pages
    def page_hash(self, url):
        r = self.conn.execute("SELECT hash FROM pages WHERE url=?", (url,)).fetchone()
        return r[0] if r else None

    def set_page(self, url, h, title, tag):
        self.conn.execute("INSERT OR REPLACE INTO pages VALUES(?,?,?,?,?)", (url, h, title, tag, now_iso()))
        self.conn.commit()

    def set_pages(self, rows):
        self.conn.executemany("INSERT OR REPLACE INTO pages VALUES(?,?,?,?,?)", [(u, h, t, g, now_iso()) for u, h, t, g in rows])
        self.conn.commit()

    # metrics
    def upsert_metrics(self, rows: list[dict]) -> int:
        n = 0
        for m in rows:
            try:
                v = float(m["value"])
            except (TypeError, ValueError):
                continue
            self.conn.execute("INSERT OR REPLACE INTO metrics VALUES(?,?,?,?,?,?,?)",
                              (m["source"], m.get("geo", ""), m["name"], str(m["period"]), v, m.get("unit", ""), now_iso()))
            n += 1
        self.conn.commit()
        return n

    def history(self, name: str, geo: str | None = None, source: str | None = None, limit: int = 24):
        q = "SELECT source, geo, name, period, value, unit FROM metrics WHERE name LIKE ?"
        args = [f"%{name}%"]
        if geo:
            q += " AND geo LIKE ?"; args.append(f"%{geo}%")
        if source:
            q += " AND source LIKE ?"; args.append(f"%{source}%")
        q += " ORDER BY source, geo, name, period DESC LIMIT ?"
        args.append(limit)
        cols = ["source", "geo", "name", "period", "value", "unit"]
        return [dict(zip(cols, r)) for r in self.conn.execute(q, args).fetchall()]

    def series_keys(self):
        return self.conn.execute("SELECT DISTINCT source, geo, name FROM metrics").fetchall()

    def latest_two(self, source, geo, name):
        return self.conn.execute(
            "SELECT period, value, unit FROM metrics WHERE source=? AND geo=? AND name=? ORDER BY period DESC LIMIT 2",
            (source, geo, name)).fetchall()

    def catalog(self):
        return self.conn.execute(
            "SELECT source, geo, name, MAX(period), COUNT(*) FROM metrics GROUP BY source, geo, name ORDER BY source").fetchall()

    # events
    def add_event(self, kind, source, title, detail="", url=""):
        if self.conn.execute("SELECT 1 FROM events WHERE kind=? AND title=? AND detail=? AND url=?",
                             (kind, title, detail, url)).fetchone():
            return  # already logged
        self.conn.execute("INSERT INTO events(ts, kind, source, title, detail, url) VALUES(?,?,?,?,?,?)",
                          (now_iso(), kind, source, title, detail, url))
        self.conn.commit()

    def recent_events(self, days: int = 7, limit: int = 100):
        cols = ["ts", "kind", "source", "title", "detail", "url"]
        rows = self.conn.execute(
            "SELECT ts, kind, source, title, detail, url FROM events WHERE ts >= datetime('now', ?) ORDER BY ts DESC LIMIT ?",
            (f"-{float(days)} days", limit)).fetchall()
        return [dict(zip(cols, r)) for r in rows]

    def log_run(self, summary: str):
        self.conn.execute("INSERT INTO runs(ts, summary) VALUES(?,?)", (now_iso(), summary))
        self.conn.commit()
