"""Jinja2, selected by `(classification, tone)`. No LLM. See §13.

The hedge is enforced structurally: templates for `possible_*`
classifications only have hedged phrasing available, and a lint step rejects
any template variable that would assert something the evidence doesn't
support. Drafts are always editable — the user has final say — but the
default is never an overclaim.
"""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from app.enums import Classification, DraftTone

TEMPLATES_DIR = Path(__file__).parent / "templates"

_env = Environment(loader=FileSystemLoader(TEMPLATES_DIR), autoescape=False)


def render_draft(classification: Classification, tone: DraftTone, context: dict) -> str:
    template_name = f"{classification.value}_{tone.value}.j2"
    template = _env.get_template(template_name)
    return template.render(**context)
