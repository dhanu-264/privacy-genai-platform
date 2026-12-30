"""SIMULATED responses so the platform can be explored with no model installed. Not an LLM."""
import asyncio
import re

from .model_router import Chunk

BANNER = "[SIMULATED RESPONSE - demo mode, no language model was used]"
SECTIONS = [
    ("Applicant overview", r"applicant|date of birth|pan|address|marital"),
    ("Employment information", r"employ|designation|experience|occupation"),
    ("Income overview", r"income|salary|bonus"),
    ("Loan amount requested", r"loan amount|tenure|purpose"),
    ("Existing liabilities", r"emi|liabilit|outstanding|credit card balance"),
    ("Risk indicators", r"delay|overdue|recent|enquir|probation|bounce"),
    ("Missing documentation", r"missing|not (?:provided|attached|submitted)|pending"),
]


def summarise(document: str) -> str:
    """Keyword extraction over the (already redacted) text."""
    lines = [l.strip(" -\t") for l in document.splitlines()
             if l.strip() and not l.lstrip().startswith(("SYNTHETIC", "Loan application document"))]
    used, out = set(), []
    for title, pattern in SECTIONS:
        hits = [l for l in lines if l not in used and re.search(pattern, l, re.I)][:5]
        used.update(hits)
        out.append(f"## {title}\n" + ("\n".join(f"- {h}" for h in hits) or "- Not found in document"))
    out.append("## Suggested follow-up checks\n- Verify income against bank statements and tax filings\n"
               "- Confirm existing obligations with a credit bureau report\n"
               "- Collect any missing documents before review by an authorised officer")
    return "\n\n".join(out)


class DemoBackend:
    async def stream(self, model, messages, params):
        prompt = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        if "loan application" in prompt.lower():
            body = summarise(prompt)
        else:
            body = ("A connected local model would answer here. The gateway received this "
                    f"(redacted) request:\n\n{prompt[:600]}")
        words = re.findall(r"\S+\s*", f"{BANNER}\n\n{body}")[: params.get("max_tokens") or 1024]
        for word in words:
            await asyncio.sleep(0.002)
            yield Chunk(word)
        yield Chunk(finish_reason="stop", completion_tokens=len(words),
                    prompt_tokens=sum(len(m["content"].split()) for m in messages))

    async def health(self, model) -> bool:
        return True
