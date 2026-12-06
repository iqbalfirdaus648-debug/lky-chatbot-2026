"""question -> query rewrite -> hybrid retrieval -> grounded answer -> checks -> repair (max 2)."""
from __future__ import annotations

import time
from pathlib import Path

from . import config
from .checks import check_answer
from .index import Index
from .llm import LLM

MAX_REPAIRS = 2


def prompt(name: str) -> str:
    return (config.PROMPTS / name).read_text(encoding="utf-8")


def format_passages(passages: list[dict]) -> str:
    kind = {"his_words": "his words", "biography": "biography"}
    return "\n\n".join(
        f"[{i}] ({kind.get(p['source_type'], p['source_type'])}) Source: {p['citation']}\n{p['text']}"
        for i, p in enumerate(passages, 1)
    )


class Bot:
    def __init__(self, provider: str = "gemini", index_path: Path = config.INDEX_FILE):
        self.llm = LLM(provider)
        self.index = Index.load(index_path)
        self.persona = prompt("persona.md")

    def ask(self, question: str, history: list[tuple[str, str]] | None = None) -> dict:
        t0 = time.time()
        calls0 = self.llm.calls
        history = (history or [])[-3:]

        # 1. rewrite the question into searchable, period-appropriate queries
        try:
            rw = self.llm.json(prompt("query_rewrite.md"), f"QUESTION: {question}", temperature=0.1)
            queries = [q for q in rw.get("queries", []) if isinstance(q, str)][:5]
            after_2015, topic = bool(rw.get("after_2015")), rw.get("topic", "other")
        except Exception:
            queries, after_2015, topic = [], False, "other"
        queries = [question] + queries

        # 2. retrieve
        passages = self.index.search(queries, k=config.TOP_K, llm=self.llm)

        # 3. answer
        convo = "".join(f"USER: {u}\nYOU: {a}\n\n" for u, a in history)
        user = (f"PASSAGES\n{format_passages(passages)}\n\n"
                + (f"EARLIER IN THIS CONVERSATION\n{convo}" if convo else "")
                + f"QUESTION\n{question}"
                + ("\n\nNOTE: this question concerns events after March 2015." if after_2015 else ""))
        answer = self.llm.text(self.persona, user, temperature=0.7)

        # 4. check, repair
        problems = check_answer(answer, passages, after_2015)
        rounds = [problems]
        n = 0
        while problems and n < MAX_REPAIRS:
            n += 1
            fix = (prompt("repair.md").replace("{problems}", "\n".join(f"- {p}" for p in problems))
                   .replace("{passages}", format_passages(passages)).replace("{question}", question)
                   .replace("{answer}", answer))
            answer = self.llm.text(self.persona, fix, temperature=0.3)
            problems = check_answer(answer, passages, after_2015)
            rounds.append(problems)

        return {
            "question": question, "answer": answer, "passages": passages, "queries": queries,
            "topic": topic, "after_2015": after_2015, "problems": problems, "check_rounds": rounds,
            "repairs": n, "llm_calls": self.llm.calls - calls0, "seconds": round(time.time() - t0, 1),
        }


def render_sources(passages: list[dict]) -> str:
    lines = []
    for i, p in enumerate(passages, 1):
        tag = "his words" if p["source_type"] == "his_words" else "biography"
        link = f" ({p['url']})" if p.get("url") else ""
        lines.append(f"[{i}] {tag}: {p['citation']}{link}")
    return "\n".join(lines)
