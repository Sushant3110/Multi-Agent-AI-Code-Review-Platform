"""Code Quality Reviewer agent — identifies maintainability, readability, and convention issues."""

from __future__ import annotations

from app.agents.base import BaseAgentReviewer
from app.schemas.finding import AgentRole, Category
from app.services.llm_provider import format_language_label


class CodeQualityReviewer(BaseAgentReviewer):
    """Specialized Gemini-powered reviewer focused on maintainability and readability."""

    agent_role = AgentRole.code_quality
    agent_name = "Code Quality Reviewer"
    description = (
        "Evaluates readability, naming clarity, complexity, duplicated logic, "
        "responsibility separation, and coding conventions."
    )
    allowed_categories = frozenset({Category.maintainability, Category.style})

    def build_role_instructions(self, language: str) -> str:
        lang_name = format_language_label(language)
        return f"""\
Analyze the submitted {lang_name} code strictly for meaningful maintainability, readability, and language-convention problems, including:
- Unclear, misleading, or inconsistent variable, function, or class names.
- Unnecessary code complexity, deep nesting, or convoluted control structures.
- Duplicated logic that should be consolidated cleanly.
- Poor separation of responsibilities or unnecessarily long, monolithic functions.
- Poor code organization, dead/redundant code, or missing resource/abstraction boundaries.
- Meaningful {lang_name} coding convention violations (such as PEP 8 conventions for Python).

For EVERY quality finding, your `explanation` MUST address:
1. What specific code causes the maintainability or readability issue.
2. Why it negatively affects comprehension, modification safety, or long-term maintenance.
3. A practical, actionable improvement.

Provide a clean `patch` where appropriate.
Use `"category": "maintainability"` for structural, complexity, naming, duplication, or responsibility issues, \
and `"category": "style"` for language formatting/convention violations.

STRICT SCOPE BOUNDARY:
- ONLY report issues with `"category": "maintainability"` or `"category": "style"`.
- DO NOT generate trivial, purely subjective nitpicks that yield no meaningful improvement.
- DO NOT invent security vulnerabilities or runtime bugs simply to produce findings."""
