"""Web chat UI (Gradio). Run locally:  GEMINI_API_KEY=... python app.py
Also deployable as a Hugging Face Space (SDK: gradio): add GEMINI_API_KEY as a Space secret."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

import gradio as gr  # noqa: E402

from lky.chat import Bot  # noqa: E402

PROVIDER = os.getenv("LLM_PROVIDER", "gemini")
bot = Bot(PROVIDER)

NOTICE = ("**AI simulation** of Lee Kuan Yew (1923-2015), answering from his public record "
          "(Wikiquote, CC BY-SA, plus a Wikipedia biography). Words in quotation marks are checked "
          "against the sources; everything else is a paraphrase or, where marked, an extrapolation.")

EXAMPLES = [
    "How should a small country survive between big powers?",
    "What did the Japanese Occupation teach you about power?",
    "What would you say about AI replacing jobs?",
    "Why do you believe in meritocracy?",
    "Apa nasihat Anda untuk anak muda Indonesia?",
]


def respond(message, history):
    pairs = []
    for h in history or []:
        if isinstance(h, dict):  # gradio "messages" format
            if h["role"] == "user":
                pairs.append([h["content"], ""])
            elif pairs:
                pairs[-1][1] = h["content"].split("\n\n---")[0]
        else:
            pairs.append([h[0], (h[1] or "").split("\n\n---")[0]])
    r = bot.ask(message, [tuple(p) for p in pairs])
    src = "\n".join(
        f"{i}. *{'his words' if p['source_type'] == 'his_words' else 'biography'}* · {p['citation']}"
        for i, p in enumerate(r["passages"], 1)
    )
    flag = "" if not r["problems"] else "\n\n⚠️ *Some checks failed on this answer: treat quotations with caution.*"
    return f"{r['answer']}{flag}\n\n---\n**Sources**\n{src}"


demo = gr.ChatInterface(
    respond,
    title="What Would Lee Kuan Yew Do?",
    description=NOTICE,
    examples=EXAMPLES,
)

if __name__ == "__main__":
    demo.launch()
