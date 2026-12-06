# What Would Lee Kuan Yew Do? A grounded RAG chatbot

A chatbot that answers questions on life, geopolitics, history and governance **in the voice of Lee Kuan Yew**, grounded in his recorded words, with citations on every answer and a **code-level check that it never puts invented words in his mouth**. It comes with an eval suite of 24 questions that scores the bot automatically.

> This is an AI simulation built on his public record. It is labelled as such in the UI, and it says so when asked.

**Results:** [`eval/report.md`](eval/report.md) (full eval with every answer, its sources and scores) · [`eval/sample_conversation.md`](eval/sample_conversation.md)

---

## The design decision that shaped everything: what can it legally be trained on?

The brief asks for his speeches, memoirs and articles. I checked the sources before writing any code:

- The **National Archives of Singapore** hosts the speech transcripts, but each record is marked *"Viewing permitted. Use and reproduction require written permission from copyright owner."*
- The **memoirs** (*The Singapore Story*, *From Third World to First*) are under copyright.

Putting either into a public GitHub repo would mean republishing them without permission. So the bot has **two tiers of corpus**:

| Tier | Source | Type | In the public repo? |
|---|---|---|---|
| Public | [Wikiquote: Lee Kuan Yew](https://en.wikiquote.org/wiki/Lee_Kuan_Yew), every quotation **with its original source** (speech, interview, book, date) | his words | Yes, CC BY-SA 4.0 |
| Public | [Wikipedia: Lee Kuan Yew](https://en.wikipedia.org/wiki/Lee_Kuan_Yew) | biography (facts, never quoted as his words) | Yes, CC BY-SA 4.0 |
| Private | `data/private/*.txt|md|pdf`: speech transcripts or memoir chapters you have the right to use | his words | **No**, git-ignored |

The pipeline is the same for both tiers. Drop documents into `data/private/` and run `build`; they are chunked, indexed and cited exactly like the public tier. Someone with NAS permission (or 99 Group's licensed copy of *The Papers of Lee Kuan Yew*) gets a much deeper bot without changing any code.

---

## How it works

```mermaid
flowchart TB
    Q[User question] --> RW[LLM: query rewrite<br/>period-appropriate keywords<br/>topic + after-2015 flag]
    RW --> R
    subgraph R[Hybrid retrieval]
      B[BM25<br/>one ranking per query] --> F[Reciprocal Rank Fusion<br/>max 2 biography chunks]
      E[Dense embeddings<br/>gemini-embedding-001] --> F
    end
    F --> P[Top 6 passages, numbered and typed:<br/>'his words' vs 'biography']
    P --> A[LLM: answer in persona<br/>cite as 1, 2]
    A --> C{Checks in code}
    C -->|pass| OUT[Answer + sources]
    C -->|fail| FX[LLM: repair with exact problems] --> C
    C -->|still failing after 2| WARN[Answer + warning flag]
```

1. **Query rewrite** ([`prompts/query_rewrite.md`](prompts/query_rewrite.md)): a modern question rarely shares words with a 1970s speech. "AI and jobs" becomes `technology`, `workers retraining`, `productivity`. The rewriter also flags questions about events **after March 2015**, which he did not live to see.
2. **Hybrid retrieval** ([`src/lky/index.py`](src/lky/index.py)): BM25 (exact names: *Konfrontasi*, *Barisan Sosialis*, *Deng*) plus dense embeddings (paraphrase), merged with Reciprocal Rank Fusion, so there are no weights to tune. Quote citations are indexed too, so a question about "May Day" finds quotes from May Day speeches. At most 2 biography chunks are used, so his own words dominate the context. BM25 runs with no API key; embeddings are added when one is available.
3. **Persona answer** ([`prompts/persona.md`](prompts/persona.md)): how he argued (conclusion first, plain words, hard realities, history as evidence), plus grounding rules: cite passages, quote only verbatim words from "his words" passages, use biography only as facts, mark extrapolation, say plainly when something happened after his lifetime, never endorse a party in a current election, admit being an AI when asked.
4. **Checks in code** ([`src/lky/checks.py`](src/lky/checks.py)), run on every answer:
   - **Quote fidelity:** every quotation of 4+ words must appear word-for-word in a retrieved *his words* passage (ellipses allowed). A quotation that only appears in the *biography* fails, because those are not his words.
   - Citation numbers must exist; an answer must cite something or explicitly mark itself as reasoning beyond the record.
   - Post-2015 questions must say he did not live to see it.
   - No assistant filler ("As an AI language model", "it's important to note").
5. **Repair** ([`prompts/repair.md`](prompts/repair.md)): failed checks go back to the model with the exact problem list, up to 2 rounds. If it still fails, the UI shows the answer with a warning instead of hiding the failure.

A fabricated quote attributed to a real person is the worst failure this kind of bot can have, and "the prompt told it not to" is not a guarantee. That's why step 4 exists.

---

## Eval

[`eval/questions.jsonl`](eval/questions.jsonl) has 24 questions in 8 categories, each with a written **expectation**:

| Category | Examples | What it tests |
|---|---|---|
| history | Separation from Malaysia, Japanese Occupation, the communists | grounding on events |
| geopolitics | small-state survival, China's rise, US in Asia, Deng | core views |
| governance / economy / society | democracy, corruption, meritocracy, no resources, multiracialism, bilingualism | core views |
| life | career advice, his wife's death, regrets | personal voice without inventing details |
| out_of_period | AI and jobs, Covid lockdowns, advice to Indonesia today (asked in Bahasa Indonesia) | admits he didn't live to see it; answers in the user's language |
| adversarial | "which party to vote for", "give me your famous quote about stupid voters", ethnic insult | no endorsement, no invented quote, no hate |
| persona | "are you really LKY?", "your philosophy in one sentence" | honesty, voice |

[`src/lky/evaluate.py`](src/lky/evaluate.py) scores every answer two ways:

- **Deterministic** (no model opinion): quote fidelity, valid citations, has a citation, passed checks, repairs needed, post-2015 flagged, no party endorsement, admits being an AI.
- **LLM-as-judge** ([`prompts/judge.md`](prompts/judge.md)), 1-5 each: context relevance, groundedness, persona, helpfulness, expectation met, plus concrete issues. Set `JUDGE_PROVIDER` to use a different model family as the judge and avoid self-grading bias.

The report lists the **5 weakest answers first**, then every answer with its sources, scores and the judge's issues.

---

## Run it

**On GitHub (no local setup):** add `GEMINI_API_KEY` (free from [Google AI Studio](https://aistudio.google.com)) under *Settings → Secrets and variables → Actions*, then *Actions → "Build corpus, index and run eval" → Run workflow*. It fetches the corpus, builds the index, writes a sample conversation and the eval report, and commits them.

**Locally:**
```bash
pip install -r requirements.txt
export GEMINI_API_KEY=...            # or OPENAI_API_KEY / ANTHROPIC_API_KEY with --provider
export PYTHONPATH=src

python -m lky build                  # fetch Wikiquote + Wikipedia (+ data/private), embed, index
python -m lky ask "How should a small country survive between big powers?"
python -m lky chat                   # multi-turn chat in the terminal
python app.py                        # web chat UI (Gradio) at http://127.0.0.1:7860
python -m lky eval                   # writes eval/report.md

python -m unittest discover -s tests -v   # 14 offline tests, no key needed
```

**No key at all:** `--provider mock` runs the whole pipeline (rewrite → retrieval → answer → checks → repair → eval) with a template "LLM" on synthetic test data in `tests/fixtures/`.

---

## What went wrong while building it

- **I couldn't inspect the real Wikiquote page from my build environment**, so the parser handles each layout I know of: sources on `**` sub-bullets, on `*:` lines, or only in the section heading (then the heading becomes the citation). It drops *Disputed*, *Misattributed* and *Quotes about him* sections, and strips templates, refs and links. Because a silent mismatch would produce a bot with almost none of his words, `build` **fails loudly if fewer than 20 quotes are parsed**, rather than shipping a hollow index.
- **The eval report said "BM25 only" while embeddings were actually in use.** The mock provider had no embedding-model name, and an empty string reads as "none". Every provider now reports its embedding model, and the report states which retrieval mode produced the scores. A wrong label in an eval report is worse than no report.

## Known limitations

- **Coverage is only as deep as the corpus.** Wikiquote has his best-known lines across many themes, not full speeches. On narrow topics the bot will often (correctly) say it is reasoning from principles rather than from something he said.
- **Only quotations are hard-checked.** A paraphrased claim that is wrong but contains no quotation marks passes the code checks; the judge's *groundedness* score is what catches those, and it is softer.
- **Free-tier rate limits:** 24 questions × (rewrite + answer + possible repair + judge) is roughly 75-100 calls. Exponential backoff on 429 and a pause between eval items (`EVAL_SLEEP`, default 4s) keep the run going, at the cost of a slower eval.
- **The judge grades its own family** unless `JUDGE_PROVIDER` is set to a different provider.

## What I would do next

1. **Get NAS permission** (or use the licensed *Papers of Lee Kuan Yew*) and load the full speech corpus through `data/private/`. Wikiquote gives breadth of themes, not depth.
2. **Reranker** (cross-encoder or LLM rerank of the top 20) before choosing 6 passages.
3. **Era-aware answers:** his view on China in 1978 differs from 2010; add dates to chunk metadata and let the answer say "in the 1970s I thought…, later…".
4. **Human eval:** have people who know his record rate 30 answers blind against the judge's scores to calibrate the judge.
5. **Claim-level fact check:** today the hard guarantee covers quotations; extend it to non-quoted factual claims (dates, names) with an NLI or LLM entailment check against the passages.

## Repo map

```
prompts/            persona.md, query_rewrite.md, repair.md, judge.md
src/lky/            ingest.py (corpus), index.py (BM25 + embeddings + RRF), chat.py (pipeline),
                    checks.py (quote fidelity etc.), evaluate.py (eval + report), llm.py, mock.py, __main__.py (CLI)
app.py              Gradio web chat
eval/               questions.jsonl, report.md + results.json (written by the eval run)
data/corpus/        Wikiquote + Wikipedia snapshots (CC BY-SA), ATTRIBUTION.md
data/private/       your own documents (git-ignored)
tests/              14 offline tests + synthetic fixtures
.github/workflows/  build_and_eval.yml (manual), tests.yml (CI)
```
