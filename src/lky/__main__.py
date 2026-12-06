"""CLI.

  python -m lky build   [--provider gemini]      fetch Wikiquote + Wikipedia (+ data/private), build index
  python -m lky ask "question" [--provider ...]  one answer with sources and check results
  python -m lky chat                             interactive chat in the terminal
  python -m lky eval   [--limit N]               run eval/questions.jsonl, write eval/report.md
"""
import argparse
import sys
from pathlib import Path

from . import config


def main() -> None:
    ap = argparse.ArgumentParser(prog="lky")
    ap.add_argument("command", choices=["build", "ask", "chat", "eval"])
    ap.add_argument("question", nargs="?")
    ap.add_argument("--provider", default="gemini", choices=["gemini", "openai", "anthropic", "mock"])
    ap.add_argument("--limit", type=int)
    ap.add_argument("--index", type=Path, default=config.INDEX_FILE)
    ap.add_argument("--wikiquote-file", type=Path, help="offline wikitext instead of fetching")
    ap.add_argument("--wikipedia-file", type=Path, help="offline extract instead of fetching")
    ap.add_argument("--no-embed", action="store_true", help="BM25 only")
    a = ap.parse_args()

    try:
        if a.command == "build":
            from .index import Index
            from .ingest import build_corpus
            from .llm import LLM
            print("[1/2] Building corpus")
            chunks = build_corpus(a.wikiquote_file, a.wikipedia_file)
            print("[2/2] Indexing")
            llm = None if a.no_embed else LLM(a.provider)
            idx = Index.build(chunks, llm)
            idx.save(a.index)
            print(f"Saved {len(chunks)} chunks -> {a.index}")

        elif a.command in ("ask", "chat"):
            from .chat import Bot, render_sources
            bot = Bot(a.provider, a.index)
            print("AI simulation of Lee Kuan Yew, grounded in his public record. Not his actual words "
                  "unless shown in quotation marks with a citation.\n")
            history = []
            questions = [a.question] if a.command == "ask" else iter(lambda: input("\nYou: ").strip(), "")
            for q in questions:
                if not q:
                    break
                r = bot.ask(q, history)
                print(f"\nLKY (simulated): {r['answer']}\n\nSources:\n{render_sources(r['passages'])}")
                if r["problems"]:
                    print(f"\n[checks still failing after {r['repairs']} repair(s): {r['problems']}]")
                history.append((q, r["answer"]))

        elif a.command == "eval":
            from .evaluate import run
            run(a.provider, a.limit, index_path=a.index)
    except KeyboardInterrupt:
        pass
    except Exception as e:
        print(f"ERROR: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
