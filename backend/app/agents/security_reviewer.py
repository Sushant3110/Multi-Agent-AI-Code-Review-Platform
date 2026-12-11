"""Security Reviewer agent — identifies vulnerabilities and insecure patterns."""

from __future__ import annotations

from app.agents.base import BaseAgentReviewer
from app.schemas.finding import AgentRole, Category
from app.services.llm_provider import format_language_label


class SecurityReviewer(BaseAgentReviewer):
    """Specialized Gemini-powered reviewer focused exclusively on security vulnerabilities."""

    agent_role = AgentRole.security
    agent_name = "Security Reviewer"
    description = (
        "Identifies SQL/command injection, hardcoded secrets, unsafe APIs, "
        "auth flaws, and insecure input/data handling."
    )
    allowed_categories = frozenset({Category.security})

    def build_role_instructions(self, language: str) -> str:
        lang_name = format_language_label(language)
        return f"""\
Analyze the submitted {lang_name} code strictly for security vulnerabilities and unsafe security practices, including:
- SQL injection, command injection, code injection, XSS, SSRF, or path traversal.
- Hardcoded credentials, API keys, passwords, tokens, or cryptographic secrets.
- Insecure input handling, missing validation, or unsafe deserialization (e.g., pickle, eval, exec, unsafe YAML/XML).
- Unsafe use of dangerous functions, APIs, shell=True, or weak cryptographic primitives.
- Authentication, authorization, privilege escalation, or session-handling weaknesses.
- Insecure data exposure, sensitive error leakage, or buffer/memory safety vulnerabilities.

For EVERY security finding, your `explanation` MUST address:
1. Why the identified code is insecure.
2. What the potential security impact or exploit scenario is.
3. A practical defensive remediation.
4. Reference to relevant retrieved security guidelines from `<approved_coding_guidelines>` if applicable (never invent citations).

Provide a concrete defensive `patch` where possible.

STRICT SCOPE BOUNDARY:
- ONLY report real or strongly evidenced security vulnerabilities (`"category": "security"`).
- DO NOT report ordinary variable naming, code formatting, indentation, or non-security refactoring suggestions.
- DO NOT report benign logic bugs unless they have a concrete security impact."""
