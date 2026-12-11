"""Review orchestrator — coordinates all review services.

In this phase, it orchestrates RAG retrieval, invokes the LLM provider review workflow
with retrieved coding guidelines as untrusted reference material, grounds findings,
and compiles the structured ReviewResponse conforming to the API contract.
"""

from __future__ import annotations

import logging
import uuid

from app.config import Settings, get_settings
from app.schemas.finding import SEVERITY_ORDER, Citation, Finding
from app.schemas.review import ReviewMode, ReviewRequest, ReviewResponse
from app.services.citation_grounding import ground_findings_with_citations
from app.services.llm_provider import GeminiProvider
from app.services.multi_agent_orchestrator import MultiAgentReviewOrchestrator
from app.services.retrieval import RetrievalService, get_retrieval_service

logger = logging.getLogger(__name__)


class ReviewOrchestrator:
    """Orchestrates code review execution across single and multi-agent review components."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_provider: GeminiProvider | None = None,
        retrieval_service: RetrievalService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm_provider = llm_provider or GeminiProvider(settings=self.settings)
        self.retrieval_service = retrieval_service or get_retrieval_service()

    async def run_multi_agent_review(self, request: ReviewRequest) -> ReviewResponse:
        """Execute a concurrent three-agent review using shared provider and retrieval services."""
        multi_orchestrator = MultiAgentReviewOrchestrator(
            settings=self.settings,
            llm_provider=self.llm_provider,
            retrieval_service=self.retrieval_service,
        )
        return await multi_orchestrator.run_review(request)

    def run_review(self, request: ReviewRequest) -> ReviewResponse:
        """Execute a review run for submitted code.

        Returns a complete ReviewResponse conforming to the API contract.
        """
        logger.info(
            "Starting review run for %s code (length: %d chars)...",
            request.language,
            len(request.code),
        )

        # 1. Retrieve relevant guideline citations using RAG
        citations: list[Citation] = []
        if self.settings.rag_enabled:
            query_text = f"{request.code[:1000]}\n{request.context or ''}".strip()
            try:
                citations = self.retrieval_service.query(
                    query_text=query_text,
                    n_results=self.settings.rag_n_results,
                    language=request.language,
                )
                logger.info("RAG retrieved %d guideline citations for %s.", len(citations), request.language)
            except Exception as exc:
                logger.warning("RAG retrieval failed during review orchestration: %s", exc)
                citations = []

        # 2. Invoke LLM Provider with retrieved citations and language
        summary, findings = self.llm_provider.review_code(
            code=request.code,
            context=request.context,
            citations=citations,
            language=request.language,
        )

        # 3. Ground findings with genuine retrieved citations
        if citations and findings:
            self._ground_findings_with_citations(findings, citations)

        # 4. Sort findings by severity priority (critical -> info)
        sorted_findings = sorted(
            findings,
            key=lambda f: SEVERITY_ORDER.get(f.severity, 99),
        )

        # 5. Construct authoritative ReviewResponse
        review_id = str(uuid.uuid4())
        submitted_at = ReviewResponse.utcnow()
        code_hash = ReviewResponse.hash_code(request.code)

        response = ReviewResponse(
            id=review_id,
            submitted_at=submitted_at,
            code_hash=code_hash,
            language=request.language,
            review_mode=ReviewMode.single,
            summary=summary,
            findings=sorted_findings,
            static_analysis_ran=False,
            rag_context_retrieved=len(citations) > 0,
        )

        logger.info(
            "Completed review run %s: %d findings identified (rag_context=%s).",
            review_id,
            len(response.findings),
            response.rag_context_retrieved,
        )
        return response

    def _ground_findings_with_citations(
        self,
        findings: list[Finding],
        citations: list[Citation],
    ) -> None:
        """Ground findings with actual retrieved citations based on relevance."""
        ground_findings_with_citations(findings, citations)
