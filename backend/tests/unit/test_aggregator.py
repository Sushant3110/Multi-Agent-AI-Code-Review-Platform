"""Unit tests for ReviewResultAggregator and conservative deduplication."""

from __future__ import annotations

from app.schemas.finding import (
    AgentRole,
    Category,
    Citation,
    Finding,
    FindingSource,
    LineRange,
    Patch,
    Severity,
    VerificationStatus,
)
from app.schemas.review import AgentExecutionStatus, AgentReviewResult
from app.services.aggregator import ReviewResultAggregator


def _finding(
    fid: str,
    *,
    agent: AgentRole,
    category: Category,
    severity: Severity,
    title: str,
    evidence: str | None = None,
    line_start: int | None = None,
    line_end: int | None = None,
    explanation: str = "Detailed explanation of the issue.",
    patch: Patch | None = None,
    citations: list[Citation] | None = None,
) -> Finding:
    lr = LineRange(start=line_start, end=line_end or line_start) if line_start else None
    return Finding(
        id=fid,
        source=FindingSource.llm,
        severity=severity,
        category=category,
        title=title,
        explanation=explanation,
        evidence=evidence,
        line_range=lr,
        patch=patch,
        citations=citations or [],
        verification_status=VerificationStatus.unverified,
        agent=agent,
        contributing_agents=[agent],
    )


class TestReviewResultAggregator:
    """Verify normalization, conservative deduplication, sorting, and failure states."""

    def test_distinct_issues_on_same_line_are_not_merged(self):
        """Two distinct issues sharing a line number must remain separate findings."""
        sec_finding = _finding(
            "f1",
            agent=AgentRole.security,
            category=Category.security,
            severity=Severity.critical,
            title="SQL Injection via string formatting",
            evidence="cur.execute(f'SELECT * FROM users WHERE id = {uid}')",
            line_start=10,
        )
        bug_finding = _finding(
            "f2",
            agent=AgentRole.bug_detection,
            category=Category.correctness,
            severity=Severity.high,
            title="Unhandled None return from fetchone",
            evidence="cur.execute(f'SELECT * FROM users WHERE id = {uid}')",
            line_start=10,
        )
        qual_finding = _finding(
            "f3",
            agent=AgentRole.code_quality,
            category=Category.style,
            severity=Severity.low,
            title="Line exceeds 79 character PEP 8 limit",
            evidence="cur.execute(f'SELECT * FROM users WHERE id = {uid}')",
            line_start=10,
        )

        results = [
            AgentReviewResult(
                agent=AgentRole.security,
                agent_name="Security Reviewer",
                description="Security",
                status=AgentExecutionStatus.completed,
                summary="Found SQLi.",
                findings=[sec_finding],
            ),
            AgentReviewResult(
                agent=AgentRole.bug_detection,
                agent_name="Bug Detection Reviewer",
                description="Bugs",
                status=AgentExecutionStatus.completed,
                summary="Found None bug.",
                findings=[bug_finding],
            ),
            AgentReviewResult(
                agent=AgentRole.code_quality,
                agent_name="Code Quality Reviewer",
                description="Quality",
                status=AgentExecutionStatus.completed,
                summary="Found line length.",
                findings=[qual_finding],
            ),
        ]

        agg = ReviewResultAggregator().aggregate(results, language="python")
        assert agg.deduplicated_count == 0
        assert len(agg.findings) == 3
        # Sorted critical -> high -> low
        assert [f.severity for f in agg.findings] == [Severity.critical, Severity.high, Severity.low]

    def test_genuine_duplicate_findings_are_merged_preserving_attribution_and_citations(self):
        cit1 = Citation(
            document_title="OWASP Security",
            chunk_text="Use parameterized queries.",
            source_file="owasp.md",
            relevance_score=0.92,
        )
        cit2 = Citation(
            document_title="Python Defensive",
            chunk_text="Validate query parameters before execution.",
            source_file="defensive.md",
            relevance_score=0.81,
        )

        f1 = _finding(
            "f1",
            agent=AgentRole.security,
            category=Category.security,
            severity=Severity.high,
            title="SQL Injection in database query",
            evidence="conn.execute(f'SELECT * FROM users WHERE id = {uid}')",
            line_start=4,
            explanation="Short explanation.",
            citations=[cit1],
        )
        f2 = _finding(
            "f2",
            agent=AgentRole.bug_detection,
            category=Category.security,
            severity=Severity.critical,
            title="SQL Injection in database query",
            evidence="conn.execute(f'SELECT * FROM users WHERE id = {uid}')",
            line_start=4,
            explanation="Detailed explanation of SQL injection vector and remediation.",
            patch=Patch(
                original="conn.execute(f'SELECT * FROM users WHERE id = {uid}')",
                suggested="conn.execute('SELECT * FROM users WHERE id = ?', (uid,))",
            ),
            citations=[cit2],
        )

        results = [
            AgentReviewResult(
                agent=AgentRole.security,
                agent_name="Security Reviewer",
                description="Security",
                status=AgentExecutionStatus.completed,
                findings=[f1],
            ),
            AgentReviewResult(
                agent=AgentRole.bug_detection,
                agent_name="Bug Detection Reviewer",
                description="Bugs",
                status=AgentExecutionStatus.completed,
                findings=[f2],
            ),
        ]

        agg = ReviewResultAggregator().aggregate(results, language="python")
        assert agg.deduplicated_count == 1
        assert len(agg.findings) == 1
        merged = agg.findings[0]
        assert merged.severity == Severity.critical
        assert merged.patch is not None
        assert len(merged.citations) == 2
        assert set(merged.contributing_agents) == {AgentRole.security, AgentRole.bug_detection}

    def test_all_failed_sets_all_failed_flag(self):
        results = [
            AgentReviewResult(
                agent=AgentRole.security,
                agent_name="Security Reviewer",
                description="Security",
                status=AgentExecutionStatus.failed,
                error_code="LLM_PROVIDER_ERROR",
            ),
            AgentReviewResult(
                agent=AgentRole.bug_detection,
                agent_name="Bug Detection Reviewer",
                description="Bugs",
                status=AgentExecutionStatus.timed_out,
                error_code="LLM_TIMEOUT",
            ),
            AgentReviewResult(
                agent=AgentRole.code_quality,
                agent_name="Code Quality Reviewer",
                description="Quality",
                status=AgentExecutionStatus.failed,
                error_code="LLM_PROVIDER_ERROR",
            ),
        ]
        agg = ReviewResultAggregator().aggregate(results, language="python")
        assert agg.all_failed is True
        assert agg.partial_failure is False
        assert agg.findings == []
