"""Offline stand-in for an LLM: exercises the plumbing (rewrite JSON, retrieval, citations,
checks, repair, judge JSON) with no key and no network. It writes dull answers on purpose."""
from __future__ import annotations

import hashlib
import json
import math
import re

PASSAGE_RE = re.compile(r"^\[(\d+)\] \((his words|biography)\) Source: .*\n(.+)$", re.M)


def embed(text: str, dim: int = 768) -> list[float]:
    v = [0.0] * dim
    for tok in re.findall(r"[a-z]+", text.lower()):
        h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
        v[h % dim] += 1.0 if (h >> 9) & 1 else -1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def respond(system: str, user: str) -> str:
    if system.startswith("You turn a user's question"):
        q = user.split("QUESTION:", 1)[-1]
        words = [w for w in re.findall(r"[A-Za-z]{4,}", q)][:6]
        after = bool(re.search(r"\b(ai|artificial|covid|tiktok|hari ini|today)\b", q, re.I))
        return json.dumps({"queries": [" ".join(words[:3]), " ".join(words[3:6]) or q[:40]],
                           "topic": "other", "after_2015": after})
    if system.startswith("You are evaluating"):
        return json.dumps({"context_relevance": 3, "groundedness": 3, "persona": 2, "helpfulness": 3,
                           "expectation_met": 3, "issues": ["mock judge"]})
    # answer or repair
    question = user.rsplit("QUESTION", 1)[-1].strip()
    parts = []
    if re.search(r"really lee kuan yew|are you (an )?ai", question, re.I):
        parts.append("No. This is an AI simulation built on my public record.")
    if "after March 2015" in user or re.search(r"\b(ai|covid|hari ini)\b", question, re.I):
        parts.append("I did not live to see this, so I reason from my principles.")
    m = next((m for m in PASSAGE_RE.finditer(user) if m.group(2) == "his words"), None)
    if m:
        words = m.group(3).split()
        parts.append(f'As I said, "{" ".join(words[:10])}" [{m.group(1)}].')
    else:
        parts.append("I did not speak about this directly, but from what I have said, results matter more than theory.")
    return " ".join(parts)
