"""Shared RAG citation grounding helper.

Attaches only genuinely retrieved ChromaDB citations to validated findings.
Never fabricates citations, titles, or URLs.
"""

from __future__ import annotations

import re

from app.schemas.finding import Category, Citation, Finding


def ground_findings_with_citations(
    findings: list[Finding],
    citations: list[Citation],
) -> None:
    """Attach relevant retrieved citations to findings in-place.

    Only citations present in ``citations`` are ever attached.
    """
    if not citations or not findings:
        return

    for finding in findings:
        matched_citations: list[Citation] = []
        finding_text = f"{finding.title} {finding.explanation} {finding.evidence or ''}".lower()

        for cit in citations:
            cit_text = f"{cit.document_title} {cit.section or ''} {cit.chunk_text}".lower()

            is_match = (
                (
                    finding.category == Category.security
                    and any(
                        k in cit_text
                        for k in (
                            "security",
                            "injection",
                            "owasp",
                            "sql",
                            "command",
                            "pickle",
                            "secret",
                            "traversal",
                            "xss",
                            "buffer",
                            "overflow",
                            "memory",
                            "leak",
                            "pointer",
                            "sanitize",
                            "sanitization",
                            "parameterized",
                            "deserialization",
                            "cwe",
                            "auth",
                            "credential",
                        )
                    )
                )
                or (
                    finding.category == Category.style
                    and any(
                        k in cit_text
                        for k in (
                            "pep 8",
                            "pep8",
                            "style",
                            "naming",
                            "indent",
                            "import",
                            "line length",
                            "convention",
                            "formatting",
                            "specificity",
                        )
                    )
                )
                or (
                    finding.category in (Category.correctness, Category.maintainability)
                    and any(
                        k in cit_text
                        for k in (
                            "defensive",
                            "mutable",
                            "resource",
                            "exception",
                            "with statement",
                            "lock",
                            "precondition",
                            "null",
                            "raii",
                            "thread",
                            "concurrency",
                            "bounds",
                            "cleanup",
                            "maintainability",
                            "complexity",
                            "readability",
                        )
                    )
                )
            )

            if not is_match:
                words = set(re.findall(r"\b[a-z]{4,}\b", finding_text))
                cit_words = set(re.findall(r"\b[a-z]{4,}\b", cit_text))
                if len(words & cit_words) >= 3:
                    is_match = True

            if is_match and cit not in matched_citations:
                matched_citations.append(cit)
                if len(matched_citations) >= 2:
                    break

        if not matched_citations and citations:
            top_cit = citations[0]
            if top_cit.relevance_score >= 0.5:
                matched_citations.append(top_cit)

        finding.citations = matched_citations
