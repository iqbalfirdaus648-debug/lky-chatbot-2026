"""Hybrid retrieval: BM25 (always) + dense embeddings (when available), fused with RRF.

BM25 alone works with no API key and is good at names and rare terms ("Konfrontasi",
"Barisan Sosialis"). Embeddings catch paraphrase ("small country survival" ~ "a tiny
red dot must be relevant"). Reciprocal Rank Fusion merges the two without tuning weights.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

from . import config

STOP = set("""a an and are as at be been but by can could did do does for from had has have he her his how i if in
into is it its me my no not of on or our she so than that the their them then there these they this to us was we
were what when where which who whom why will with would you your yours about should shall may might also just very
""".split())


def stem(w: str) -> str:
    for suf in ("ingly", "ations", "ation", "ments", "ment", "ness", "ities", "ity", "ings", "ing", "ies", "ied",
                "ed", "es", "ly", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)] + ("y" if suf in ("ies", "ied", "ities") else "")
    return w


def tokenize(text: str) -> list[str]:
    return [stem(t) for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP and len(t) > 1]


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.4, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.len = [len(d) for d in docs]
        self.avg = sum(self.len) / max(1, len(docs))
        df = Counter(t for d in docs for t in set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, q: list[str]) -> list[float]:
        out = []
        for tf, ln in zip(self.tf, self.len):
            s = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * ln / self.avg))
            out.append(s)
        return out


def _cos(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class Index:
    def __init__(self, chunks: list[dict], embeddings: dict[str, list[float]] | None = None, embed_model: str = ""):
        self.chunks = chunks
        self.embeddings = embeddings or {}
        self.embed_model = embed_model
        # Index the citation too: "Speech at the NTUC May Day Rally" makes a quote findable by occasion.
        self.bm25 = BM25([tokenize(c["text"] + " " + c.get("citation", "") + " " + c.get("section", "")) for c in chunks])

    # ---------- persistence ----------
    @classmethod
    def build(cls, chunks: list[dict], llm=None, log=print) -> "Index":
        emb, model = {}, ""
        if llm is not None and llm.can_embed():
            try:
                vecs = llm.embed([c["text"] for c in chunks], task="RETRIEVAL_DOCUMENT")
                emb = {c["id"]: [round(x, 5) for x in v] for c, v in zip(chunks, vecs)}
                model = llm.embed_model or llm.provider
                log(f"  embedded {len(emb)} chunks with {model}")
            except Exception as e:  # dense is a bonus; never block the build on it
                log(f"  embeddings unavailable ({e}); BM25 only")
        return cls(chunks, emb, model)

    def save(self, path: Path = config.INDEX_FILE) -> None:
        path.write_text(json.dumps({"embed_model": self.embed_model, "chunks": self.chunks,
                                    "embeddings": self.embeddings}, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: Path = config.INDEX_FILE) -> "Index":
        d = json.loads(path.read_text(encoding="utf-8"))
        return cls(d["chunks"], d.get("embeddings"), d.get("embed_model", ""))

    # ---------- search ----------
    def search(self, queries: list[str], k: int = config.TOP_K, llm=None, rrf_k: int = 60) -> list[dict]:
        """Each query contributes a BM25 ranking (+ a dense ranking if possible); fuse all with RRF."""
        rankings: list[list[int]] = []
        for q in queries:
            s = self.bm25.scores(tokenize(q))
            ranked = [i for i in sorted(range(len(s)), key=lambda i: -s[i]) if s[i] > 0][:50]
            if ranked:
                rankings.append(ranked)
        if self.embeddings and llm is not None and llm.can_embed():
            try:
                qv = llm.embed([" ; ".join(queries)], task="RETRIEVAL_QUERY")[0]
                sims = [(_cos(qv, self.embeddings[c["id"]]) if c["id"] in self.embeddings else -1) for c in self.chunks]
                rankings.append(sorted(range(len(sims)), key=lambda i: -sims[i])[:50])
                rankings.append(rankings[-1])          # dense ranking counts double: one per query set
            except Exception:
                pass
        fused: dict[int, float] = {}
        for r in rankings:
            for rank, i in enumerate(r):
                fused[i] = fused.get(i, 0.0) + 1.0 / (rrf_k + rank + 1)
        top = sorted(fused, key=lambda i: -fused[i])
        # Keep at most 2 biography chunks so his own words dominate the context.
        out, bio = [], 0
        for i in top:
            c = self.chunks[i]
            if c["source_type"] == "biography":
                if bio >= 2:
                    continue
                bio += 1
            out.append({**c, "score": round(fused[i], 5)})
            if len(out) >= k:
                break
        return out
