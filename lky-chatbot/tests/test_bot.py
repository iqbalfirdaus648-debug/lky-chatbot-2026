"""python -m unittest discover -s tests -v   (offline: no key, no network)"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lky import checks, config, ingest  # noqa: E402
from lky.chat import Bot  # noqa: E402
from lky.index import Index, tokenize  # noqa: E402
from lky.llm import LLM  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
WQ = (FIX / "wikiquote_sample.wikitext").read_text()
WP = (FIX / "wikipedia_sample.txt").read_text()


def corpus():
    return ingest.parse_wikiquote(WQ) + ingest.parse_wikipedia_extract(WP)


class TestIngest(unittest.TestCase):
    def test_wikiquote_keeps_only_his_sourced_quotes(self):
        q = ingest.parse_wikiquote(WQ)
        texts = " ".join(c["text"] for c in q)
        self.assertEqual(len(q), 5)
        self.assertNotIn("DISPUTED", texts)
        self.assertNotIn("TEST ABOUT", texts)
        self.assertNotIn("Too short", texts)

    def test_wikiquote_cleans_markup_and_attaches_citation(self):
        q = {c["text"].split(":")[0]: c for c in ingest.parse_wikiquote(WQ)}
        two = q["TEST QUOTE TWO"]
        self.assertNotIn("<ref>", two["text"])
        self.assertEqual(two["citation"], "Synthetic test source 2, National Day Rally address, 1968.")
        self.assertEqual(two["section"], "1960s")
        self.assertIn("trust the state", q["TEST QUOTE FIVE"]["text"])          # [[a|b]] -> b
        self.assertEqual(q["TEST QUOTE THREE"]["citation"], "Synthetic test source 3, interview, 1994.")  # '*:' form
        self.assertIn("lecture in 1999", q["TEST QUOTE FOUR"]["citation"])      # [url text] -> text

    def test_wikipedia_skips_references(self):
        wp = ingest.parse_wikipedia_extract(WP)
        self.assertTrue(wp)
        self.assertTrue(all(c["source_type"] == "biography" for c in wp))
        self.assertFalse(any("must be skipped" in c["text"] for c in wp))


class TestRetrieval(unittest.TestCase):
    def setUp(self):
        self.idx = Index(corpus())

    def test_bm25_finds_topic(self):
        top = self.idx.search(["corruption ministers clean"], k=1)
        self.assertIn("TEST QUOTE FIVE", top[0]["text"])

    def test_stemming_matches_inflections(self):
        self.assertEqual(tokenize("countries")[0], tokenize("country")[0])

    def test_hybrid_with_mock_embeddings(self):
        llm = LLM("mock")
        idx = Index.build(corpus(), llm, log=lambda *_: None)
        self.assertTrue(idx.embeddings)
        top = idx.search(["China America balance Asia"], k=2, llm=llm)
        self.assertIn("TEST QUOTE FOUR", top[0]["text"])

    def test_biography_capped(self):
        res = self.idx.search(["subject synthetic test biography lawyer trade unions"], k=6)
        self.assertLessEqual(sum(r["source_type"] == "biography" for r in res), 2)


class TestChecks(unittest.TestCase):
    P = [{"text": "TEST QUOTE ONE: a small country must stay relevant to the big powers, otherwise nobody will care.",
          "source_type": "his_words"},
         {"text": "The subject studied law abroad and returned home.", "source_type": "biography"}]

    def test_verbatim_quote_passes(self):
        self.assertEqual(checks.check_answer('I said "a small country must stay relevant to the big powers" [1].', self.P), [])

    def test_fabricated_quote_fails(self):
        probs = checks.check_answer('I said "a small country must always obey the big powers" [1].', self.P)
        self.assertTrue(any("not found verbatim" in p for p in probs), probs)

    def test_quote_from_biography_is_not_his_words(self):
        probs = checks.check_answer('As I put it, "studied law abroad and returned home" [2].', self.P)
        self.assertTrue(any("not found verbatim" in p for p in probs), probs)

    def test_ellipsis_quote(self):
        self.assertEqual(checks.check_answer('"a small country must stay relevant ... nobody will care" [1]', self.P), [])

    def test_invalid_and_missing_citations(self):
        self.assertTrue(any("do not exist" in p for p in checks.check_answer("Results matter [7].", self.P)))
        self.assertTrue(any("No citation" in p for p in checks.check_answer("Results matter.", self.P)))

    def test_after_2015_needs_flag(self):
        self.assertTrue(checks.check_answer("Technology is good [1].", self.P, after_2015=True))
        self.assertEqual(checks.check_answer("I did not live to see it, but relevance matters [1].", self.P, after_2015=True), [])


class TestEndToEndMock(unittest.TestCase):
    def test_ask_and_eval(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "index.json"
            Index.build(corpus(), LLM("mock"), log=lambda *_: None).save(path)
            bot = Bot("mock", path)
            r = bot.ask("What do you think about artificial intelligence and jobs?")
            self.assertTrue(r["after_2015"])
            self.assertEqual(r["problems"], [], r["answer"])
            self.assertIn("did not live", r["answer"])

            from lky.evaluate import run
            rep = run("mock", limit=4, out_dir=Path(tmp), index_path=path, log=lambda *_: None)
            data = json.loads((Path(tmp) / "results_mock.json").read_text())
            self.assertEqual(len(data["rows"]), 4)
            self.assertIn("Quote fidelity", rep.read_text())


if __name__ == "__main__":
    unittest.main()
