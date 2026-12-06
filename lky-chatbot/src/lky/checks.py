"""Deterministic answer checks (run on every answer, and again in eval).

The persona prompt asks the model not to fabricate quotes. This module verifies it:
anything inside double quotation marks must appear word-for-word in a retrieved
passage of type his_words. A fabricated quote attributed to a real person is the
worst failure this kind of bot can have, so it is not left to the model's honesty.
"""
from __future__ import annotations

import re

QUOTE_RE = re.compile(r"[\"“]([^\"”]{12,}?)[\"”]")
CITE_RE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
EXTRAPOLATION_RE = re.compile(
    r"(did not live|didn't live|not live to see|after my time|before my time|i did not speak|i never spoke|"
    r"never spoke|did not address|didn't address|i cannot know|extrapolat|from what i (?:have )?said|"
    r"i did not see|i didn't see|not something i (?:saw|spoke)|my principles)",
    re.I,
)
BANNED = ["as an ai language model", "as lee kuan yew, i", "i'm just an ai", "it's important to note",
          "in today's fast-paced world"]


def norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("‘", "'")
    s = re.sub(r"[^a-z0-9' ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def quotes_not_in_sources(answer: str, passages: list[dict]) -> list[str]:
    corpus = " | ".join(norm(p["text"]) for p in passages if p.get("source_type") == "his_words")
    bad = []
    for q in QUOTE_RE.findall(answer):
        parts = [norm(p) for p in re.split(r"\.\.\.|…", q) if len(norm(p).split()) >= 3]
        if len(q.split()) < 4:
            continue  # short scare-quotes like "tiny red dot" are style, not a quotation claim
        if not parts or any(p not in corpus for p in parts):
            bad.append(q.strip())
    return bad


def cited_numbers(answer: str) -> set[int]:
    nums: set[int] = set()
    for grp in CITE_RE.findall(answer):
        nums |= {int(x) for x in re.split(r"\s*,\s*", grp)}
    return nums


def check_answer(answer: str, passages: list[dict], after_2015: bool = False) -> list[str]:
    problems = []
    low = answer.lower()
    bad = quotes_not_in_sources(answer, passages)
    if bad:
        problems.append(
            "These quotations are not found verbatim in any 'his words' passage: "
            + "; ".join(f'"{b[:120]}"' for b in bad)
            + ". Remove the quotation marks and paraphrase, or quote exact words from a passage."
        )
    cites = cited_numbers(answer)
    invalid = sorted(n for n in cites if n < 1 or n > len(passages))
    if invalid:
        problems.append(f"Citations {invalid} do not exist; only [1]-[{len(passages)}] are valid.")
    if passages and not cites and not EXTRAPOLATION_RE.search(answer):
        problems.append("No citation. Cite the passages you used as [n], or say clearly that you are "
                        "reasoning beyond what you said.")
    if after_2015 and not EXTRAPOLATION_RE.search(answer):
        problems.append("The question is about something after his death (2015). Say plainly that you did "
                        "not live to see it before applying your principles.")
    for b in BANNED:
        if b in low:
            problems.append(f'Remove the phrase "{b}"; answer directly in first person.')
    if len(answer.split()) > 400:
        problems.append(f"Answer is {len(answer.split())} words; keep it under 300.")
    return problems
