from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "prompts"
DATA = ROOT / "data"
CORPUS_DIR = DATA / "corpus"           # public, redistributable sources (committed)
PRIVATE_DIR = DATA / "private"         # your own copies of speeches/memoirs (git-ignored)
INDEX_FILE = DATA / "index.json"
EVAL_DIR = ROOT / "eval"

WIKIQUOTE_API = ("https://en.wikiquote.org/w/api.php?action=parse&page=Lee_Kuan_Yew"
                 "&prop=wikitext&format=json&formatversion=2")
WIKIPEDIA_API = ("https://en.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1"
                 "&titles=Lee_Kuan_Yew&format=json&formatversion=2")
USER_AGENT = "lky-rag-chatbot/1.0 (assessment project; https://github.com/)"

# Wikiquote sections that are NOT his own words
EXCLUDE_SECTIONS = ("quotes about", "about lee", "disputed", "misattributed", "see also",
                    "external links", "references", "sources", "further reading")

CHUNK_WORDS, CHUNK_OVERLAP = 220, 40
TOP_K = 6
