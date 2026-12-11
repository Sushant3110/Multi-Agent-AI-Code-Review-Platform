"""Multi-agent review orchestrator — executes three independent Gemini reviewers concurrently."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Sequence

from app.agents import (
    BaseAgentReviewer,
    BugDetectionReviewer,
    CodeQualityReviewer,
    SecurityReviewer,
)
from app.config import Settings, get_settings
from app.schemas.finding import AgentRole, Citation
from app.schemas.review import (
    AgentExecutionStatus,
    AgentReviewResult,
    ReviewMode,
    ReviewRequest,
    ReviewResponse,
)
from app.services.aggregator import ReviewResultAggregator
from app.services.llm_provider import (
    GeminiProvider,
    LLMConfigurationError,
    LLMProviderError,
    LLMQuotaExceededError,
    LLMResponseValidationError,
    LLMTimeoutError,
)
from app.services.retrieval import RetrievalService, get_retrieval_service

logger = logging.getLogger(__name__)


class MultiAgentReviewOrchestrator:
    """Coordinates parallel RAG retrieval, independent agent execution, and result aggregation."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_provider: GeminiProvider | None = None,
        retrieval_service: RetrievalService | None = None,
        aggregator: ReviewResultAggregator | None = None,
        reviewers: Sequence[BaseAgentReviewer] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm_provider = llm_provider or GeminiProvider(settings=self.settings)
        self.retrieval_service = retrieval_service or get_retrieval_service()
        self.aggregator = aggregator or ReviewResultAggregator()
        self.reviewers: tuple[BaseAgentReviewer, ...] = (
            tuple(reviewers)
            if reviewers is not None
            else (
                SecurityReviewer(self.llm_provider),
                BugDetectionReviewer(self.llm_provider),
                CodeQualityReviewer(self.llm_provider),
            )
        )

    async def _retrieve_role_citations(
        self,
        reviewer: BaseAgentReviewer,
        request: ReviewRequest,
    ) -> list[Citation]:
        """Retrieve role-specific RAG citations for one reviewer without blocking the event loop."""
        if not self.settings.rag_enabled:
            return []

        try:
            return await asyncio.to_thread(
                self.retrieval_service.query_for_agent,
                request.code,
                reviewer.agent_role,
                request.language,
                request.context,
                self.settings.rag_n_results,
            )
        except Exception as exc:
            logger.warning(
                "Role-specific RAG retrieval failed for %s: %s",
                reviewer.agent_name,
                exc,
            )
            return []

    async def _run_single_reviewer(
        self,
        reviewer: BaseAgentReviewer,
        request: ReviewRequest,
        citations: list[Citation],
    ) -> AgentReviewResult:
        """Run one reviewer independently, converting unexpected errors into failed status."""
        try:
            return await reviewer.review(
                code=request.code,
                language=request.language,
                context=request.context,
                citations=citations,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Unhandled error running %s: %s", reviewer.agent_name, exc)
            return AgentReviewResult(
                agent=reviewer.agent_role,
                agent_name=reviewer.agent_name,
                description=reviewer.description,
                status=AgentExecutionStatus.failed,
                summary="",
                findings=[],
                rag_context_retrieved=len(citations) > 0,
                error_message=f"{reviewer.agent_name} failed unexpectedly.",
                error_code="AGENT_INTERNAL_ERROR",
            )

    async def run_review(self, request: ReviewRequest) -> ReviewResponse:
        """Execute all three specialized reviewers concurrently and aggregate results."""
        logger.info(
            "Starting multi-agent review for %s code (length: %d chars)...",
            request.language,
            len(request.code),
        )

        # 1. Fail fast before spawning tasks if Gemini API key is missing
        if not self.settings.has_gemini_key():
            raise LLMConfigurationError(
                "Gemini API key is not configured. Please set GEMINI_API_KEY in backend/.env"
            )

        # 2. Retrieve role-appropriate RAG context concurrently for all three agents
        rag_tasks = [
            asyncio.create_task(self._retrieve_role_citations(reviewer, request))
            for reviewer in self.reviewers
        ]
        try:
            rag_outcomes = await asyncio.gather(*rag_tasks, return_exceptions=True)
        except asyncio.CancelledError:
            for t in rag_tasks:
                t.cancel()
            await asyncio.gather(*rag_tasks, return_exceptions=True)
            raise

        citations_by_role: dict[AgentRole, list[Citation]] = {}
        for reviewer, outcome in zip(self.reviewers, rag_outcomes, strict=True):
            if isinstance(outcome, BaseException):
                logger.warning("RAG retrieval error for %s: %s", reviewer.agent_name, outcome)
                citations_by_role[reviewer.agent_role] = []
            else:
                citations_by_role[reviewer.agent_role] = outcome

        # 3. Launch all three independent Gemini reviewers concurrently
        agent_tasks = [
            asyncio.create_task(
                self._run_single_reviewer(
                    reviewer,
                    request,
                    citations_by_role.get(reviewer.agent_role, []),
                )
            )
            for reviewer in self.reviewers
        ]

        try:
            raw_results = await asyncio.gather(*agent_tasks, return_exceptions=True)
        except asyncio.CancelledError:
            for t in agent_tasks:
                t.cancel()
            await asyncio.gather(*agent_tasks, return_exceptions=True)
            raise

        agent_results: list[AgentReviewResult] = []
        for reviewer, res in zip(self.reviewers, raw_results, strict=True):
            if isinstance(res, BaseException):
                logger.error("Agent task %s raised exception: %s", reviewer.agent_name, res)
                agent_results.append(
                    AgentReviewResult(
                        agent=reviewer.agent_role,
                        agent_name=reviewer.agent_name,
                        description=reviewer.description,
                        status=AgentExecutionStatus.failed,
                        error_message=f"{reviewer.agent_name} failed to execute.",
                        error_code="AGENT_INTERNAL_ERROR",
                    )
                )
            else:
                agent_results.append(res)

        # 4. Aggregate, normalize, deduplicate, and summarize
        aggregated = self.aggregator.aggregate(agent_results, language=request.language)

        # 5. If ALL reviewers failed, raise an explicit provider failure
        if aggregated.all_failed:
            self._raise_complete_failure(agent_results)

        review_id = str(uuid.uuid4())
        response = ReviewResponse(
            id=review_id,
            submitted_at=ReviewResponse.utcnow(),
            code_hash=ReviewResponse.hash_code(request.code),
            language=request.language,
            review_mode=ReviewMode.multi_agent,
            summary=aggregated.summary,
            findings=aggregated.findings,
            agent_results=aggregated.agent_results,
            partial_failure=aggregated.partial_failure,
            deduplicated_count=aggregated.deduplicated_count,
            static_analysis_ran=False,
            rag_context_retrieved=aggregated.rag_context_retrieved,
        )

        logger.info(
            "Completed multi-agent review %s: %d combined findings (deduped=%d, partial_failure=%s).",
            review_id,
            len(response.findings),
            response.deduplicated_count,
            response.partial_failure,
        )
        return response

    def _raise_complete_failure(self, agent_results: list[AgentReviewResult]) -> None:
        """Map total failure across all agents to the most accurate LLMProviderError."""
        codes = {r.error_code for r in agent_results if r.error_code}
        if "LLM_CONFIG_ERROR" in codes:
            raise LLMConfigurationError(
                "All reviewer agents failed due to Gemini configuration or authentication errors."
            )
        if "LLM_QUOTA_EXCEEDED" in codes:
            raise LLMQuotaExceededError(
                "All reviewer agents failed because Gemini API quota or rate limit was exceeded."
            )
        if codes == {"LLM_TIMEOUT"}:
            raise LLMTimeoutError("All three reviewer agents timed out before completing analysis.")
        if "LLM_VALIDATION_ERROR" in codes and len(codes) == 1:
            raise LLMResponseValidationError(
                "All reviewer agents returned invalid or unparseable responses."
            )
        raise LLMProviderError(
            "All three reviewer agents failed to complete analysis. Please retry later."
        )
