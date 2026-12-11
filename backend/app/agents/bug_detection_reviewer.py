"""Bug Detection Reviewer agent — identifies programming correctness and runtime bugs."""

from __future__ import annotations

from app.agents.base import BaseAgentReviewer
from app.schemas.finding import AgentRole, Category
from app.services.llm_provider import format_language_label


class BugDetectionReviewer(BaseAgentReviewer):
    """Specialized Gemini-powered reviewer focused on correctness bugs and runtime failures."""

    agent_role = AgentRole.bug_detection
    agent_name = "Bug Detection Reviewer"
    description = (
        "Detects logic errors, incorrect control flow, boundary failures, "
        "null/empty input bugs, and runtime exceptions."
    )
    allowed_categories = frozenset({Category.correctness})

    def build_role_instructions(self, language: str) -> str:
        lang_name = format_language_label(language)
        return f"""\
Analyze the submitted {lang_name} code strictly for actual or reasonably demonstrable correctness bugs and runtime failures, including:
- Logical errors, inverted conditions, off-by-one errors, or incorrect boolean expressions.
- Incorrect control flow (unreachable branches, missing return values, improper loop termination, broken state transitions).
- Potential runtime exceptions (e.g., ZeroDivisionError, KeyError, IndexError, AttributeError, NullPointerException, unhandled exceptions).
- Incorrect variable usage, shadowed/uninitialized variables, or mutable default argument traps.
- Null, None, undefined, or empty input handling failures.
- Boundary-condition failures, unhandled edge cases, resource leaks, or incorrect assumptions about input or program state.

For EVERY correctness finding, your `explanation` MUST address:
1. Why the identified code is incorrect.
2. A concrete failure scenario (specific input or state that triggers the bug).
3. Expected behavior versus actual behavior.
4. A corrected implementation approach.

Provide a concrete `patch` fixing the bug where possible.

STRICT SCOPE BOUNDARY:
- ONLY report demonstrable correctness issues (`"category": "correctness"`).
- DO NOT report something as a bug merely because of coding style, naming, formatting, or subjective preference.
- DO NOT report pure security vulnerabilities unless the defect is specifically a broken correctness invariant outside security scope."""
