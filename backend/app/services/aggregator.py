"""Result aggregator and conservative deduplicator for multi-agent reviews."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.schemas.finding import (
    SEVERITY_ORDER,
    AgentRole,
    Citation,
    Finding,
    FindingSource,
    LineRange,
    VerificationStatus,
)
from app.schemas.review import AgentExecutionStatus, AgentReviewResult

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "this", "that", "from", "into", "your",
    "code", "line", "file", "value", "using", "used", "should", "could",
    "would", "when", "where", "which", "while", "without", "within",
})


@dataclass
class AggregatedReviewResult:
    """Output produced by ReviewResultAggregator."""

    findings: list[Finding]
    summary: str
    agent_results: list[AgentReviewResult]
    partial_failure: bool
    all_failed: bool
    deduplicated_count: int
    rag_context_retrieved: bool


def _tokenize(text: str) -> set[str]:
    """Extract meaningful lowercase tokens for conservative similarity checks."""
    raw = re.findall(r"[a-z0-9_]{3,}", text.lower())
    return {tok for tok in raw if tok not in _STOPWORDS}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _normalize_snippet(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text.strip()).lower()


def _lines_close(a: LineRange | None, b: LineRange | None) -> bool:
    """Return True if two line ranges overlap or lie within 1 line of each other."""
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return max(a.start, b.start) <= min(a.end, b.end) + 1


def _are_genuine_duplicates(a: Finding, b: Finding) -> bool:
    """Conservative duplicate check.

    Two findings on the same line or function are NOT considered duplicates
    unless they describe substantially the same defect.
    """
    if not _lines_close(a.line_range, b.line_range):
        return False

    title_sim = _jaccard(_tokenize(a.title), _tokenize(b.title))
    ev_a = _normalize_snippet(a.evidence)
    ev_b = _normalize_snippet(b.evidence)
    same_evidence = bool(ev_a and ev_b and (ev_a == ev_b or (len(ev_a) >= 12 and (ev_a in ev_b or ev_b in ev_a))))

    if a.category == b.category:
        if title_sim >= 0.65:
            return True
        return bool(same_evidence and title_sim >= 0.40)

    # Cross-category merges are even stricter so distinct issues on the same line stay separate.
    return same_evidence and title_sim >= 0.70


def _merge_citations(first: list[Citation], second: list[Citation]) -> list[Citation]:
    merged: list[Citation] = []
    seen: set[tuple[str, str | None, str]] = set()
    for cit in (*first, *second):
        key = (cit.source_file, cit.section, cit.chunk_text[:80])
        if key not in seen:
            seen.add(key)
            merged.append(cit)
    return merged


def _merge_two_findings(existing: Finding, incoming: Finding) -> Finding:
    """Merge a confirmed duplicate finding while preserving attribution, evidence, and citations."""
    existing_rank = (SEVERITY_ORDER.get(existing.severity, 99), -len(existing.explanation))
    incoming_rank = (SEVERITY_ORDER.get(incoming.severity, 99), -len(incoming.explanation))

    primary, secondary = (existing, incoming) if existing_rank <= incoming_rank else (incoming, existing)

    contributing: list[AgentRole] = []
    for role in (
        *(primary.contributing_agents or ([primary.agent] if primary.agent else [])),
        *(secondary.contributing_agents or ([secondary.agent] if secondary.agent else [])),
    ):
        if role not in contributing:
            contributing.append(role)

    merged_citations = _merge_citations(primary.citations, secondary.citations)
    merged_patch = primary.patch or secondary.patch
    merged_evidence = primary.evidence or secondary.evidence
    merged_line_range = primary.line_range or secondary.line_range

    return primary.model_copy(
        update={
            "contributing_agents": contributing,
            "citations": merged_citations,
            "patch": merged_patch,
            "evidence": merged_evidence,
            "line_range": merged_line_range,
        }
    )


class ReviewResultAggregator:
    """Aggregates, normalizes, deduplicates, and summarizes multi-agent findings."""

    def aggregate(
        self,
        agent_results: list[AgentReviewResult],
        language: str,
    ) -> AggregatedReviewResult:
        completed = [r for r in agent_results if r.status == AgentExecutionStatus.completed]
        failed = [r for r in agent_results if r.status in (AgentExecutionStatus.failed, AgentExecutionStatus.timed_out)]

        all_failed = len(completed) == 0 and len(agent_results) > 0
        partial_failure = len(completed) > 0 and len(failed) > 0
        rag_context_retrieved = any(r.rag_context_retrieved for r in agent_results)

        normalized_findings: list[Finding] = []
        for result in completed:
            for finding in result.findings:
                contributing = list(finding.contributing_agents) if finding.contributing_agents else [result.agent]
                if result.agent not in contributing:
                    contributing.insert(0, result.agent)
                normalized = finding.model_copy(
                    update={
                        "source": FindingSource.llm,
                        "verification_status": VerificationStatus.unverified,
                        "agent": finding.agent or result.agent,
                        "contributing_agents": contributing,
                    }
                )
                normalized_findings.append(normalized)

        deduped: list[Finding] = []
        deduplicated_count = 0
        for candidate in normalized_findings:
            merged_idx: int | None = None
            for idx, existing in enumerate(deduped):
                if _are_genuine_duplicates(existing, candidate):
                    merged_idx = idx
                    break

            if merged_idx is not None:
                deduped[merged_idx] = _merge_two_findings(deduped[merged_idx], candidate)
                deduplicated_count += 1
            else:
                deduped.append(candidate)

        sorted_findings = sorted(
            deduped,
            key=lambda f: SEVERITY_ORDER.get(f.severity, 99),
        )

        summary = self._build_summary(
            language=language,
            completed=completed,
            failed=failed,
            findings=sorted_findings,
        )

        return AggregatedReviewResult(
            findings=sorted_findings,
            summary=summary,
            agent_results=agent_results,
            partial_failure=partial_failure,
            all_failed=all_failed,
            deduplicated_count=deduplicated_count,
            rag_context_retrieved=rag_context_retrieved,
        )

    def _build_summary(
        self,
        *,
        language: str,
        completed: list[AgentReviewResult],
        failed: list[AgentReviewResult],
        findings: list[Finding],
    ) -> str:
        if not completed:
            return "All specialized reviewer agents failed to complete analysis."

        completed_names = ", ".join(r.agent_name for r in completed)
        total = len(findings)

        if total == 0:
            base = (
                f"Multi-agent {language} review completed ({completed_names}). "
                "No substantiated issues were reported."
            )
        else:
            high_or_crit = sum(1 for f in findings if f.severity.value in ("critical", "high"))
            base = (
                f"Multi-agent {language} review completed across {len(completed)}/3 reviewers "
                f"({completed_names}), identifying {total} unique finding"
                f"{'s' if total != 1 else ''}"
                + (f" ({high_or_crit} critical/high)." if high_or_crit else ".")
            )

        if failed:
            failed_names = ", ".join(
                f"{r.agent_name} ({r.status.value.replace('_', ' ')})" for r in failed
            )
            base += f" Partial failure: {failed_names} did not complete."

        highlights = [r.summary.strip() for r in completed if r.summary and r.summary.strip()]
        if highlights:
            combined_highlights = " ".join(highlights[:3])
            if len(combined_highlights) > 600:
                combined_highlights = combined_highlights[:597].rstrip() + "..."
            return f"{base} {combined_highlights}"

        return base
