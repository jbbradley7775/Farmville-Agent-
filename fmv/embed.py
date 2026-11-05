"""Pluggable embedding providers. All return list[list[float]]."""
import hashlib
import os
import re

import numpy as np
import requests


class Embedder:
    def __init__(self, cfg: dict):
        e = cfg["embeddings"]
        self.provider = e.get("provider", "hash")
        self.model = e.get("model", "")
        self._st = None

    # -- public -------------------------------------------------------------
    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        fn = getattr(self, f"_{self.provider.replace('-', '_')}", None)
        if fn is None:
            raise ValueError(f"Unknown embeddings provider: {self.provider}")
        out = []
        for i in range(0, len(texts), 64):
            out.extend(fn(texts[i:i + 64]))
        return out

    # -- providers ----------------------------------------------------------
    def _sentence_transformers(self, texts):
        if self._st is None:
            from sentence_transformers import SentenceTransformer  # lazy: heavy import
            self._st = SentenceTransformer(self.model or "all-MiniLM-L6-v2")
        return self._st.encode(texts, normalize_embeddings=True).tolist()

    def _openai(self, texts):
        r = requests.post(
            "https://api.openai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
            json={"model": self.model or "text-embedding-3-small", "input": texts}, timeout=60)
        r.raise_for_status()
        return [d["embedding"] for d in r.json()["data"]]

    def _voyage(self, texts):
        r = requests.post(
            "https://api.voyageai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {os.environ['VOYAGE_API_KEY']}"},
            json={"model": self.model or "voyage-3.5-lite", "input": texts}, timeout=60)
        r.raise_for_status()
        return [d["embedding"] for d in r.json()["data"]]

    def _ollama(self, texts):
        base = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
        r = requests.post(f"{base}/api/embed", json={"model": self.model or "nomic-embed-text", "input": texts}, timeout=120)
        r.raise_for_status()
        return r.json()["embeddings"]

    def _hash(self, texts, dim: int = 768):
        """Dependency-free hashing embedder (word + bigram features). Good enough for keyword-ish
        retrieval and for offline tests; switch to a real model for production."""
        vecs = []
        for t in texts:
            v = np.zeros(dim, dtype=np.float32)
            toks = re.findall(r"[a-z0-9$%.]+", t.lower())
            feats = toks + [a + "_" + b for a, b in zip(toks, toks[1:])]
            for f in feats:
                h = int(hashlib.md5(f.encode()).hexdigest(), 16)
                v[h % dim] += 1.0 if (h >> 64) & 1 else -1.0
            n = np.linalg.norm(v)
            vecs.append((v / n if n else v).tolist())
        return vecs
