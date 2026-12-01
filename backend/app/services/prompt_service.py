"""Loads versioned prompt templates from app/prompts/ ($placeholders, string.Template)."""

from functools import cache
from pathlib import Path
from string import Template

PROMPT_DIR = Path(__file__).resolve().parents[1] / "prompts"
# Active version per template. Older files are kept for comparison; bump a
# version by adding <name>_vN.md and changing it here.
PROMPT_VERSIONS = {
    "system": "v4",
    "chunk": "v2",
    "merge": "v2",
    "single": "v2",
    # PHASE 8-5: used only when project history is given (meetings without it keep the prompts above)
    "system_history": "v2",
    "single_history": "v2",
    "merge_history": "v2",
    # PHASE G: personal AI chat
    "chat_system": "v1",
    # PHASE H: report drafts
    "report_system": "v1",
    # PHASE I: optional opening summary of a mail
    "email_summary": "v1",
    # Project Intelligence PI-2: meeting briefing (questions / suggested agenda)
    "briefing_system": "v1", "decision_certainty": "v1",
    # PI-7: summary sentences of the risk signals (no predictions)
    "risk_summary": "v1",
    "change_impact": "v1",  # SI-H
    "meeting_candidates": "v1",  # SI-H
    "work_assist": "v1",  # role-based workspace PHASE 5: a work item's AI panel (suggestions in their own field)
    "dev_assist": "v1",  # role-based workspace PHASE 6: development support (code draft / review / error log / test cases)
}


@cache
def _template(name: str) -> Template:
    return Template((PROMPT_DIR / f"{name}_{PROMPT_VERSIONS[name]}.md").read_text(encoding="utf-8"))


def render(name: str, **values: object) -> str:
    """Fills a template. Missing placeholders raise KeyError (no silent blanks)."""
    return _template(name).substitute({k: str(v) for k, v in values.items()})


def system_prompt(glossary: str = "", with_history: bool = False) -> str:
    """System rules, plus the past-records rules and the glossary section when they apply."""
    base = render("system")
    if with_history:
        base = f"{base.rstrip()}\n\n{render('system_history').rstrip()}\n"
    return f"{base.rstrip()}\n\n{glossary}\n" if glossary else base
