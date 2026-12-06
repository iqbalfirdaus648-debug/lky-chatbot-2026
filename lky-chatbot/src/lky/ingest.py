"""Build the corpus.

Sources, by licence:
  - Wikiquote "Lee Kuan Yew"  -> his words, each with its original citation. CC BY-SA 4.0, committed.
  - Wikipedia "Lee Kuan Yew"  -> third-person biography for facts. CC BY-SA 4.0, committed.
  - data/private/*.txt|md|pdf -> anything you have the right to use (e.g. NAS speech transcripts
                                 viewed for research, your own copy of the memoirs). Never committed.

Speeches on the National Archives of Singapore site are marked "Viewing permitted. Use and
reproduction require written permission from copyright owner", so they are not bundled here.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from pathlib import Path

from . import config


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def _cid(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:10]


# ---------------- wikitext cleaning ----------------

def clean_wikitext(s: str) -> str:
    s = re.sub(r"<ref[^>/]*/>", "", s)
    s = re.sub(r"<ref[^>]*>.*?</ref>", "", s, flags=re.S)
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    for _ in range(4):  # innermost templates first; {{w|Target|Label}} -> Label
        s = re.sub(r"\{\{\s*w\s*\|([^{}|]*)\|([^{}]*)\}\}", r"\2", s)
        s = re.sub(r"\{\{\s*w\s*\|([^{}]*)\}\}", r"\1", s)
        s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", s)          # [[A|B]] -> B
    s = re.sub(r"\[https?://\S+\s+([^\]]*)\]", r"\1", s)             # [url text] -> text
    s = re.sub(r"\[https?://\S+\]", "", s)
    s = re.sub(r"'{2,}", "", s)                                      # bold/italic
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_wikiquote(wikitext: str, url: str = "https://en.wikiquote.org/wiki/Lee_Kuan_Yew") -> list[dict]:
    """'* quote' lines, with the following '** source' / '*: source' line as the citation."""
    chunks: list[dict] = []
    h2 = h3 = ""
    excluded = False
    cur: dict | None = None

    def flush():
        nonlocal cur
        if cur and len(cur["text"].split()) >= 6:
            cur["id"] = "wq-" + _cid(cur["text"])
            chunks.append(cur)
        cur = None

    for raw in wikitext.splitlines():
        line = raw.rstrip()
        m = re.match(r"^(={2,4})\s*(.*?)\s*\1\s*$", line)
        if m:
            flush()
            level, name = len(m.group(1)), clean_wikitext(m.group(2))
            if level == 2:
                h2, h3 = name, ""
                excluded = any(x in name.lower() for x in config.EXCLUDE_SECTIONS)
            else:
                h3 = name
            continue
        if excluded:
            continue
        if re.match(r"^\*(?![*:])", line):
            flush()
            text = clean_wikitext(line[1:])
            if text:
                cur = {"text": text, "source_type": "his_words", "citation": "", "section": h3 or h2,
                       "url": url, "license": "CC BY-SA 4.0 (Wikiquote)"}
        elif cur and re.match(r"^(\*\*|\*:|::?)", line):
            src = clean_wikitext(re.sub(r"^[*:]+", "", line))
            if src:
                cur["citation"] = (cur["citation"] + "; " + src).strip("; ") if cur["citation"] else src
    flush()
    for c in chunks:
        c["citation"] = c["citation"] or f"Wikiquote, section '{c['section']}'"
    return chunks


def _window(words: list[str], size: int, overlap: int):
    step = max(1, size - overlap)
    for i in range(0, max(1, len(words) - overlap), step):
        yield " ".join(words[i : i + size])


def parse_wikipedia_extract(extract: str, url: str = "https://en.wikipedia.org/wiki/Lee_Kuan_Yew") -> list[dict]:
    chunks, section, buf = [], "Introduction", []

    def flush():
        words = " ".join(buf).split()
        for part in _window(words, config.CHUNK_WORDS, config.CHUNK_OVERLAP):
            if len(part.split()) >= 30:
                chunks.append({"id": "wp-" + _cid(section, part[:80]), "text": part, "source_type": "biography",
                               "citation": f"Wikipedia, 'Lee Kuan Yew', section '{section}'", "section": section,
                               "url": url, "license": "CC BY-SA 4.0 (Wikipedia)"})

    for line in extract.splitlines():
        m = re.match(r"^=+\s*(.*?)\s*=+$", line.strip())
        if m:
            flush()
            section, buf = m.group(1), []
            if section.lower() in ("see also", "notes", "references", "further reading", "external links", "bibliography"):
                section = "__skip__"
        elif section != "__skip__" and line.strip():
            buf.append(line.strip())
    flush()
    return chunks


def load_private(folder: Path = config.PRIVATE_DIR) -> list[dict]:
    """Your own documents. First line 'Title: ...' (optional) becomes the citation."""
    chunks = []
    for f in sorted(folder.glob("**/*")):
        if f.suffix.lower() not in (".txt", ".md", ".pdf") or f.name.startswith("README"):
            continue
        if f.suffix.lower() == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                print(f"  skip {f.name}: pip install pypdf to read PDFs")
                continue
            text = "\n".join(p.extract_text() or "" for p in PdfReader(str(f)).pages)
        else:
            text = f.read_text(encoding="utf-8", errors="ignore")
        first = text.strip().splitlines()[0] if text.strip() else ""
        title = first[6:].strip() if first.lower().startswith("title:") else f.stem.replace("_", " ")
        for part in _window(text.split(), config.CHUNK_WORDS, config.CHUNK_OVERLAP):
            chunks.append({"id": "pv-" + _cid(f.name, part[:80]), "text": part, "source_type": "his_words",
                           "citation": title, "section": "", "url": "", "license": "private (not redistributed)"})
    return chunks


def build_corpus(offline_wikiquote: Path | None = None, offline_wikipedia: Path | None = None,
                 log=print) -> list[dict]:
    config.CORPUS_DIR.mkdir(parents=True, exist_ok=True)
    wq_cache, wp_cache = config.CORPUS_DIR / "wikiquote.wikitext", config.CORPUS_DIR / "wikipedia.txt"

    if offline_wikiquote:
        wikitext = offline_wikiquote.read_text(encoding="utf-8")
    else:
        try:
            resp = _get_json(config.WIKIQUOTE_API)
            if "parse" not in resp:
                raise RuntimeError(f"Wikiquote API error: {resp.get('error', resp)}")
            wikitext = resp["parse"]["wikitext"]
            wq_cache.write_text(wikitext, encoding="utf-8")
        except Exception as e:
            if not wq_cache.exists():
                raise
            log(f"  Wikiquote fetch failed ({e}); using cached copy")
            wikitext = wq_cache.read_text(encoding="utf-8")

    if offline_wikipedia:
        extract = offline_wikipedia.read_text(encoding="utf-8")
    else:
        try:
            extract = _get_json(config.WIKIPEDIA_API)["query"]["pages"][0]["extract"]
            wp_cache.write_text(extract, encoding="utf-8")
        except Exception as e:
            if not wp_cache.exists():
                raise
            log(f"  Wikipedia fetch failed ({e}); using cached copy")
            extract = wp_cache.read_text(encoding="utf-8")

    wq, wp, pv = parse_wikiquote(wikitext), parse_wikipedia_extract(extract), load_private()
    if len(wq) < 20 and not offline_wikiquote:
        # The parser expects '* quote' / '** source' lines. If the page layout changed, fail loudly
        # instead of shipping a bot that has almost none of his words.
        raise RuntimeError(f"Only {len(wq)} quotes parsed from Wikiquote; check {wq_cache} and parse_wikiquote().")
    log(f"  Wikiquote: {len(wq)} quotes | Wikipedia: {len(wp)} biography chunks | private: {len(pv)} chunks")
    seen, chunks = set(), []
    for c in wq + wp + pv:
        if c["id"] not in seen:
            seen.add(c["id"])
            chunks.append(c)
    return chunks
