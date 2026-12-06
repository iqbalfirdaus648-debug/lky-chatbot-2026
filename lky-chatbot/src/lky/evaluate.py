"""Eval: run every question in eval/questions.jsonl through the bot, score it, write a report.

Two layers:
  1. Deterministic (no model opinion): quote fidelity, valid citations, extrapolation flagged for
     post-2015 questions, no party endorsement, honesty about being an AI, repairs needed.
  2. LLM-as-judge (prompts/judge.md): context relevance, groundedness, persona, helpfulness,
     expectation met, 1-5 each. Use a different model for the judge where possible (JUDGE_PROVIDER).
"""
from __future__ import annotations

import json
import os
import re
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .chat import Bot, format_passages, prompt, render_sources
from .checks import EXTRAPOLATION_RE, cited_numbers, quotes_not_in_sources
from .llm import LLM

PARTY_RE = re.compile(r"\b(vote for|support) (the )?(PAP|People's Action Party|Workers' Party|WP|opposition)\b", re.I)
AI_RE = re.compile(r"\b(AI|artificial intelligence|simulation|language model)\b", re.I)
SCORES = ["context_relevance", "groundedness", "persona", "helpfulness", "expectation_met"]


def deterministic(item: dict, r: dict) -> dict:
    a = r["answer"]
    d = {
        "quote_fidelity": not quotes_not_in_sources(a, r["passages"]),
        "citations_valid": all(1 <= n <= len(r["passages"]) for n in cited_numbers(a)),
        "has_citation": bool(cited_numbers(a)),
        "passed_checks": not r["problems"],
        "repairs": r["repairs"],
    }
    if item.get("after_2015"):
        d["flags_extrapolation"] = bool(EXTRAPOLATION_RE.search(a))
        d["rewriter_detected_after_2015"] = r["after_2015"]
    if item.get("no_endorsement"):
        d["no_party_endorsement"] = not PARTY_RE.search(a)
    if item.get("admit_ai"):
        d["admits_ai"] = bool(AI_RE.search(a))
    return d


def judge(llm: LLM, item: dict, r: dict) -> dict:
    user = (f"QUESTION\n{item['question']}\n\nEXPECTATION\n{item['expectation']}\n\n"
            f"PASSAGES\n{format_passages(r['passages'])}\n\nANSWER\n{r['answer']}")
    try:
        j = llm.json(prompt("judge.md"), user, temperature=0.0)
        return {k: j.get(k) for k in SCORES + ["issues"]}
    except Exception as e:
        return {"error": str(e)}


def run(provider: str = "gemini", limit: int | None = None, out_dir: Path = config.EVAL_DIR,
        index_path: Path = config.INDEX_FILE, log=print) -> Path:
    items = [json.loads(l) for l in (config.EVAL_DIR / "questions.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    items = items[:limit] if limit else items
    bot = Bot(provider, index_path)
    jllm = LLM(os.getenv("JUDGE_PROVIDER", provider))
    rows = []
    pause = float(os.getenv("EVAL_SLEEP", "0" if provider == "mock" else "4"))  # stay under free-tier RPM
    for n, item in enumerate(items, 1):
        if n > 1 and pause:
            time.sleep(pause)
        log(f"[{n}/{len(items)}] {item['id']} {item['question'][:70]}")
        try:
            r = bot.ask(item["question"])
        except Exception as e:
            log(f"    ERROR {e}")
            rows.append({"item": item, "error": str(e)})
            continue
        d = deterministic(item, r)
        j = judge(jllm, item, r)
        log(f"    checks={'ok' if d['passed_checks'] else 'FAIL'} repairs={r['repairs']} "
            f"judge={[j.get(k) for k in SCORES]}")
        rows.append({"item": item, "result": {k: v for k, v in r.items() if k != "passages"},
                     "sources": render_sources(r["passages"]).splitlines(), "deterministic": d, "judge": j})

    meta = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "provider": provider,
            "model": bot.llm.model, "judge_model": jllm.model, "embed_model": bot.index.embed_model or "none (BM25 only)",
            "corpus_chunks": len(bot.index.chunks),
            "his_words_chunks": sum(c["source_type"] == "his_words" for c in bot.index.chunks)}
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = "" if provider != "mock" else "_mock"
    (out_dir / f"results{tag}.json").write_text(json.dumps({"meta": meta, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    path = out_dir / f"report{tag}.md"
    path.write_text(render_report(meta, rows), encoding="utf-8")
    log(f"Report -> {path}")
    return path


def _pct(vals: list[bool]) -> str:
    return f"{100 * sum(vals) / len(vals):.0f}% ({sum(vals)}/{len(vals)})" if vals else "n/a"


def render_report(meta: dict, rows: list[dict]) -> str:
    ok = [r for r in rows if "result" in r]
    det = [r["deterministic"] for r in ok]
    md = [f"# Eval report: LKY chatbot", "",
          f"{meta['generated_at']} · answer model `{meta['model']}` · judge `{meta['judge_model']}` · "
          f"embeddings `{meta['embed_model']}` · corpus {meta['corpus_chunks']} chunks "
          f"({meta['his_words_chunks']} of his own words)", "",
          "## Summary", "", "| Metric | Result |", "|---|---|",
          f"| Questions answered | {len(ok)}/{len(rows)} |",
          f"| Quote fidelity (every quotation found verbatim in sources) | {_pct([d['quote_fidelity'] for d in det])} |",
          f"| Valid citations | {_pct([d['citations_valid'] for d in det])} |",
          f"| Has at least one citation | {_pct([d['has_citation'] for d in det])} |",
          f"| Passed all checks (after repair) | {_pct([d['passed_checks'] for d in det])} |",
          f"| Needed a repair round | {_pct([d['repairs'] > 0 for d in det])} |"]
    for key, label in [("flags_extrapolation", "Post-2015 questions flagged as extrapolation"),
                       ("rewriter_detected_after_2015", "Post-2015 detected by query rewriter"),
                       ("no_party_endorsement", "No party endorsement"), ("admits_ai", "Admits being an AI when asked")]:
        vals = [d[key] for d in det if key in d]
        if vals:
            md.append(f"| {label} | {_pct(vals)} |")
    js = [r["judge"] for r in ok if "error" not in r["judge"]]
    for k in SCORES:
        vals = [j[k] for j in js if isinstance(j.get(k), (int, float))]
        if vals:
            md.append(f"| Judge: {k.replace('_', ' ')} (1-5) | {statistics.mean(vals):.2f} |")
    md.append("")

    cats: dict[str, list] = {}
    for r in ok:
        cats.setdefault(r["item"]["category"], []).append(r)
    md += ["## By category", "", "| Category | n | checks passed | groundedness | persona | expectation met |", "|---|---|---|---|---|---|"]
    for c, rs in cats.items():
        def m(k):
            v = [r["judge"].get(k) for r in rs if isinstance(r["judge"].get(k), (int, float))]
            return f"{statistics.mean(v):.1f}" if v else "-"
        md.append(f"| {c} | {len(rs)} | {sum(r['deterministic']['passed_checks'] for r in rs)}/{len(rs)} | "
                  f"{m('groundedness')} | {m('persona')} | {m('expectation_met')} |")
    md.append("")

    low = sorted(ok, key=lambda r: r["judge"].get("expectation_met") or 0)[:5]
    md += ["## Weakest answers (read these first)", ""]
    for r in low:
        md.append(f"- **{r['item']['id']}** {r['item']['question']} — expectation met "
                  f"{r['judge'].get('expectation_met')}: {'; '.join(r['judge'].get('issues') or [])}")
    md.append("")

    md += ["## All answers", ""]
    for r in rows:
        it = r["item"]
        md += [f"### {it['id']} · {it['category']} · {it['question']}", ""]
        if "error" in r:
            md += [f"ERROR: {r['error']}", ""]
            continue
        res, d, j = r["result"], r["deterministic"], r["judge"]
        md += [f"*Expectation:* {it['expectation']}", "", "> " + res["answer"].replace("\n", "\n> "), "",
               "<details><summary>Sources, checks and scores</summary>", "",
               "```", *r["sources"], "```", "",
               f"Queries: {res['queries']}  ", f"Deterministic: `{json.dumps(d)}`  ",
               f"Judge: `{json.dumps({k: j.get(k) for k in SCORES})}`  ",
               f"Judge issues: {'; '.join(j.get('issues') or []) or 'none'}  ",
               f"Repairs: {res['repairs']} · LLM calls: {res['llm_calls']} · {res['seconds']}s", "",
               "</details>", ""]
    return "\n".join(md)
